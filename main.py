import argparse
import base64
import json
import logging
from logging.handlers import RotatingFileHandler
import re
import subprocess
import sys
import threading
import sqlite3
from pathlib import Path

from core.brain import Brain, ROOT
from core.live import present
from tools.computer import Desktop
from core.organizer import Organizer
from core.store import Store
from core.voice_output import VoiceOutput, render_disposable
from tools.reminders import Alerts


def speech_command():
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
            "RemoteSigned", "-File", str(ROOT / "core" / "voice.ps1")]


def exchange(process, mode, text=""):
    process.stdin.write(json.dumps({"mode": mode, "text": text}) + "\n")
    process.stdin.flush()
    line = process.stdout.readline()
    if not line:
        raise OSError("Windows speech stopped. Check the default sound devices and microphone permissions.")
    return json.loads(line)["text"]


class Announcer:
    def __init__(self, typed, voice, speech_backend="windows", *, desktop_notification=True):
        self.typed, self.voice = typed, voice
        self.speech_backend = speech_backend
        self.desktop_notification = desktop_notification
        self.lock = threading.Lock()
        self.generation = 0

    def __call__(self, message):
        print("\nJARVIS:", message, flush=True)
        if self.typed:
            return
        with self.lock:
            self.generation += 1
            try:
                payload = {"text": message, "voice": self.voice, "notify": self.desktop_notification}
                if self.speech_backend == "piper":
                    try:
                        audio = render_disposable(message, self.speech_backend)
                        payload["wave"] = base64.b64encode(audio).decode("ascii")
                    except Exception as error:
                        logging.getLogger("jarvis").warning("Local alert voice unavailable (%s)", type(error).__name__)
                subprocess.run(speech_command()[:-1] + [str(ROOT / "core" / "alert.ps1")],
                               input=json.dumps(payload),
                               encoding="utf-8", check=True, timeout=90,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            except (subprocess.SubprocessError, OSError):
                logging.getLogger("jarvis").warning("Windows reminder speech failed")
                print("Reminder shown in the terminal. Windows speech was unavailable.", flush=True)
            finally:
                self.generation += 1

    def exchange(self, process, mode, text=""):
        if mode in {"speak", "speak-wave", "chime"}:
            with self.lock:
                return exchange(process, mode, text)
        with self.lock:
            generation = self.generation
        heard = exchange(process, mode)
        # Discard microphone input that overlaps a spoken reminder.
        return heard if self.generation == generation else ""


def capture(recognizer, announcer, seconds=None, **options):
    if not announcer:
        return recognizer.listen(seconds, **options)
    with announcer.lock:
        generation = announcer.generation
    try:
        text = recognizer.listen(seconds, **options)
    except recognizer.audio.PortAudioError as exc:
        raise OSError(f"Microphone unavailable: {exc}") from exc
    return text if generation == announcer.generation else ""


def voice_loop(brain, announcer=None, recognizer=None, push=False, on_bridge=None, on_sleep=None,
               speech_backend="windows", on_conversation=None, resume_conversation=False,
               on_phase=None, discard_on_abort=False):
    talk = announcer.exchange if announcer else exchange
    output = VoiceOutput(speech_backend)
    conversation = recognizer is not None and not push
    phase = None

    def report(value):
        nonlocal phase
        if on_phase and value != phase:
            phase = value
            on_phase(value)

    with subprocess.Popen(speech_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW) as process:
        try:
            if on_bridge:
                on_bridge(process)
            def say(message, end_interrupt=None):
                def play(bridge, mode, text):
                    if end_interrupt and end_interrupt() == "abort":
                        return "abort"
                    report("speaking")
                    return talk(bridge, mode, text)
                return output.speak(play, process, message)

            def answer(command):
                if not conversation:
                    return present(brain.reply_live, command, say)
                watching = True
                talk(process, "start-interrupt")

                def listen_for_abort():
                    interruption = talk(process, "poll-interrupt")
                    if interruption == "abort":
                        report("ending")
                    return interruption

                def end_interrupt():
                    nonlocal watching
                    if watching:
                        watching = False
                        return talk(process, "end-interrupt")

                try:
                    return present(brain.reply_live, command, lambda message: say(message, end_interrupt),
                                   listen_for_abort, discard_on_abort=discard_on_abort)
                finally:
                    end_interrupt()

            def listen(*, chime=False):
                seconds = float("inf") if conversation else None
                return capture(recognizer, announcer, seconds, chime=chime, on_phase=report,
                               check_abort=(lambda wave: talk(process, "abort-audio", wave)) if conversation else None)

            while True:
                if conversation and resume_conversation:
                    # A reminder briefly releases the microphone. Resume the existing conversation.
                    resume_conversation = False
                    heard = "Jarvis"
                elif push:
                    input("Press Enter to speak. ")
                    heard = "Jarvis"
                else:
                    print("Listening for Jarvis...", flush=True)
                    heard = ""
                    while not heard:
                        report("waiting")
                        if recognizer:
                            packet = talk(process, "wake-audio")
                            if packet.startswith("wav:"):
                                report("working")
                            heard = recognizer.wake(packet)
                        else:
                            heard = talk(process, "wake")
                if conversation and on_conversation:
                    on_conversation(True)
                command = re.sub(r"^(?:hey[,\s]+)?jarvis\b[\s,.:!?-]*", "", heard,
                                 flags=re.IGNORECASE).strip()
                if not command:
                    print("Listening for your question...", flush=True)
                    if recognizer:
                        report("preparing")
                        command = listen(chime=True)
                    else:
                        talk(process, "chime")
                        command = talk(process, "command")
                    if not command and not conversation:
                        say("I didn't catch that.")
                aborted = False
                while command or conversation:
                    if not command:
                        command = listen()
                        continue
                    print("You:", command)
                    instruction = " ".join(command.lower().replace(",", " ").strip(" .!?").split())
                    control = re.sub(r"^(?:hey )?jarvis ", "", instruction).removeprefix("please ")
                    if control.removesuffix(" please") in {"abort", "stop listening", "end conversation"}:
                        aborted = True
                        break
                    if instruction == "go to sleep":
                        process.stdin.close()
                        process.wait(timeout=5)
                        if on_sleep:
                            on_sleep()
                        else:
                            input("Microphone closed. Press Enter to resume.")
                        return
                    if instruction in {"stop", "quiet"}:
                        if conversation:
                            command = ""
                            continue
                        break
                    report("working")
                    if hasattr(brain, "reply_live"):
                        interrupted = answer(command)
                    else:
                        reply = brain.reply(command)
                        print("JARVIS:", reply, flush=True)
                        interrupted = say(reply)
                    if interrupted == "abort":
                        aborted = True
                        break
                    if push:
                        break
                    print("Listening for a follow-up...", flush=True)
                    command = listen() if recognizer else talk(process, "follow")
                release_worker = conversation and on_conversation and on_conversation(False)
                if aborted:
                    if hasattr(brain, "end_voice_session"):
                        brain.end_voice_session()
                    say("Back to standby.")
                if release_worker:
                    return
        finally:
            process.stdin.close()
            process.terminate()


def main():
    parser = argparse.ArgumentParser(description="JARVIS personal assistant")
    parser.add_argument("--database", type=Path, default=ROOT / "data" / "jarvis.db",
                        help="SQLite organizer file (default: data/jarvis.db)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--text", action="store_true", help="Chat without microphone or speakers")
    group.add_argument("--audio-test", action="store_true", help="Recognize synthetic speech in memory")
    group.add_argument("--device-check", action="store_true", help="Open the default audio endpoints briefly")
    group.add_argument("--wake-check", action="store_true", help="Measure wake phrase recognition without running commands")
    group.add_argument("--voice-check", action="store_true", help="Transcribe one phrase without executing it")
    group.add_argument("--push-to-talk", action="store_true", help="Press Enter for each spoken request")
    args = parser.parse_args()
    if not any((args.text,args.push_to_talk,args.voice_check,args.audio_test,args.device_check,args.wake_check)) and args.database == ROOT/"data"/"jarvis.db":
        endpoint=ROOT/"data"/"desktop-session.json"
        try:
            from urllib.request import Request, urlopen
            import re
            session=json.loads(endpoint.read_text())
            if re.fullmatch(r"http://127\.0\.0\.1:\d+",session["url"]):
                req=Request(session["url"]+"/status",headers={"Authorization":"Bearer "+session["token"]})
                with urlopen(req,timeout=1) as response:
                    state=json.load(response)["state"]
                print(f"JARVIS is already running in the tray ({state}). Press Ctrl+Alt+J to type.")
                return 0
        except (OSError,ValueError,KeyError):
            pass
    if args.wake_check:
        return subprocess.call(speech_command() + ["-WakeCheck"])
    if args.audio_test or args.device_check:
        status = subprocess.call(speech_command() + ["-Probe" if args.audio_test else "-DeviceCheck"])
        if status or args.device_check:
            return status
        import io, base64, wave
        from core.transcription import Transcriber
        recognizer = Transcriber(json.loads((ROOT/"config.yaml").read_text()))
        for phrase, required in [("Start a focus timer for ten minutes.", ("focus","timer","minutes")),
                                 ("Note this down. The meeting is tomorrow.", ("meeting","tomorrow"))]:
            data = subprocess.check_output(speech_command()+["-Sample"],input=phrase.encode())
            heard = recognizer.decode(io.BytesIO(base64.b64decode(data)))
            print("Whisper heard:", heard, flush=True)
            if not all(word in heard.lower().split() for word in required):
                return 1
        silence = io.BytesIO()
        with wave.open(silence,"wb") as wav:
            wav.setparams((1,2,16000,0,"NONE","not compressed"))
            wav.writeframes(bytes(64000))
        silence.seek(0)
        if recognizer.decode(silence):
            return 1
        print("Silence produced no command.")
        return 0
    try:
        config = json.loads((ROOT / "config.yaml").read_text(encoding="utf-8-sig"))
        if config["provider"] not in {"gemini", "auto", "local"}:
            raise ValueError("provider must be gemini, auto or local")
        for name in ("wake_confidence", "abort_confidence"):
            if not 0 <= config.get(name, config["wake_confidence"]) <= 1:
                raise ValueError(f"{name} must be between zero and one")
        limit = config.get("task_nudges_per_day", 1)
        if type(limit) is not int or limit < 0:
            raise ValueError("task_nudges_per_day must be a nonnegative integer")
        for name in ("listen_seconds", "follow_up_seconds", "session_idle_seconds"):
            if not 0 < config[name] <= 86400:
                raise ValueError(f"{name} must be positive and at most one day")
        for name in ("voice", "city", "ollama_model", "groq_model"):
            if not isinstance(config[name], str):
                raise ValueError(f"{name} must be text")
        brain = Brain(config)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        print(f"Check config.yaml and system_prompt.txt: {exc}", file=sys.stderr)
        return 2
    # Keep only operating events in the log. Transcripts and credentials stay out.
    try:
        logs = ROOT / "data" / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(logs / "jarvis.log", maxBytes=250_000,
                                      backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger = logging.getLogger("jarvis")
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    except OSError:
        print("The diagnostics log is unavailable.", file=sys.stderr)
    try:
        store = Store(args.database)
    except (sqlite3.Error, OSError, ValueError) as exc:
        print(f"Could not open the organizer database: {exc}", file=sys.stderr)
        return 2
    recognizer = None
    if not args.text:
        try:
            from core.transcription import Transcriber
            print("Loading local English speech model...", flush=True)
            recognizer = Transcriber(config)
            mic = recognizer.audio.query_devices(recognizer.device,"input")
            print("Microphone:", mic["name"], flush=True)
            if args.voice_check:
                print("Speak now. This check only displays the transcript.", flush=True)
                phrase = recognizer.listen()
                print("Heard:", phrase or "Unclear or silent.")
                print(f"Peak input level: {recognizer.peak:.1%}")
                if recognizer.peak < .01:
                    print("Very little signal. Check the input meter in Windows Settings > System > Sound > Input.")
                elif recognizer.peak >= .99:
                    print("The microphone peaked near clipping. Lower the Windows input volume and try again.")
                return 0 if phrase else 1
        except Exception as exc:
            print(f"Speech setup failed: {exc}. Use --text or check the speech setup guide.", file=sys.stderr)
            if args.voice_check:
                return 1
            args.text = True
    announcer = Announcer(args.text, config["voice"], config.get("speech_backend", "windows"))
    alerts = Alerts(store, announcer)
    organizer = Organizer(store, brain, nudge_limit=config.get("task_nudges_per_day", 1), desktop=Desktop(config, store), city=config["city"])
    try:
        alerts.start()
        return run_session(args.text, organizer, alerts, announcer, recognizer, args.push_to_talk)
    finally:
        alerts.close()


def run_session(typed, organizer, alerts, announcer, recognizer=None, push=False):
    class Session:
        def reply_live(self, command, emit):
            alerts.drain(report_missed=True)
            return organizer.reply(command, emit)

        def end_voice_session(self):
            organizer.end_voice_session()

    session = Session()
    if not typed:
        try:
            while True:
                voice_loop(session, announcer, recognizer, push, speech_backend=announcer.speech_backend)
        except OSError as exc:
            print(f"{exc}\nSwitching to typed input.", file=sys.stderr)
            announcer.typed = True
    print("JARVIS text mode. Type quit to exit.")
    while True:
        command = input("You: ").strip()
        if command.lower() in {"exit", "quit"}:
            return 0
        if command:
            present(session.reply_live, command)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (EOFError, KeyboardInterrupt):
        print("\nJARVIS closed.")
