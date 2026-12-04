"""Own voice capture in a separate process so a pause releases both microphone clients."""
import ctypes
from ctypes import wintypes
import json
import logging
import multiprocessing
import os
from pathlib import Path
import threading
import time

from core.brain import ROOT

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.OpenProcess.argtypes = [wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
kernel.OpenProcess.restype = wintypes.HANDLE
kernel.TerminateProcess.argtypes = [wintypes.HANDLE,wintypes.UINT]
kernel.CloseHandle.argtypes = [wintypes.HANDLE]


def voice_worker(pipe, database, resume_conversation=False):
    def host_watch():
        multiprocessing.parent_process().join()
        os._exit(0)
    threading.Thread(target=host_watch,daemon=True).start()
    from main import Announcer, Organizer, Store, Brain, Desktop, exchange, voice_loop
    from core.transcription import Transcriber
    config = json.loads((ROOT / "config.yaml").read_text(encoding="utf-8"))
    store = Store(database)
    org = Organizer(store, Brain(config), nudge_limit=config.get("task_nudges_per_day",1),
                    desktop=Desktop(config,store),city=config["city"])
    class Session:
        def reply_live(self, command, emit):
            return org.reply(command, emit)

        def end_voice_session(self):
            org.end_voice_session()

    # Whisper loads on the first utterance. Waiting for the wake word only needs Windows speech.
    class LazyRecognizer:
        instance = None

        def load(self):
            if self.instance is None:
                self.instance = Transcriber(config)
            return self.instance

        def wake(self, packet):
            return self.load().wake(packet) if packet.startswith("wav:") else packet

        def listen(self, seconds=None, **options):
            return self.load().listen(seconds, **options)

        @property
        def audio(self):
            return self.load().audio

    def ready(process):
        pipe.send(("bridge",process.pid))
        exchange(process,"ready")
        pipe.send(("ready",0))

    def conversation_changed(active):
        pipe.send(("conversation", active))
        # A clean worker restart releases the local speech models when returning to standby.
        return not active and config["provider"] == "gemini"

    try:
        voice_loop(Session(), Announcer(False,config["voice"]), LazyRecognizer(),
                   on_bridge=ready, on_sleep=lambda: pipe.send(("pause",0)),
                   speech_backend=config.get("speech_backend", "windows"),
                   on_conversation=conversation_changed,
                   resume_conversation=resume_conversation,
                   discard_on_abort=config["provider"] == "gemini",
                   on_phase=lambda phase: pipe.send(("phase", phase)))
    except Exception as error:
        pipe.send(("failure", type(error).__name__))
        raise
    finally:
        pipe.close()


class Listener:
    def __init__(self, database, state_dir):
        self.database = database
        self.state_file = Path(state_dir)/"listening.json"
        self.lock = threading.RLock()
        self.paused = self.state_file.exists() and json.loads(self.state_file.read_text())["paused"]
        self.proc = self.pipe = self.bridge = None
        self.bridge_pid = 0
        self.state = "paused" if self.paused else "starting"
        self.phase = self.state
        self.restarts = self.failures = 0
        self.restart_at = 0
        self.closed = self.alerting = False
        self.in_conversation = False

    def _events(self):
        while self.pipe:
            try:
                if not self.pipe.poll():
                    break
                kind, value = self.pipe.recv()
            except (EOFError, BrokenPipeError):
                break
            if kind == "bridge":
                self.bridge_pid = value
                self.bridge = kernel.OpenProcess(0x100001,False,value)
            elif kind == "ready":
                self.state = "listening"
                self.phase = "waiting"
                self.failures = 0
            elif kind == "conversation":
                self.in_conversation = value
                self.state = "conversation" if value else "listening"
            elif kind == "phase":
                self.phase = value
            elif kind == "failure":
                logging.warning("Voice session stopped (%s)", value)
            elif kind == "pause":
                self._persist(True)

    def _persist(self, paused):
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"paused":paused}))
        tmp.replace(self.state_file)
        self.paused = paused

    def _stop(self):
        if self.proc:
            if self.proc.is_alive():
                self.proc.terminate()
            self.proc.join(4)
            self._events()
            self.proc.close()
            self.pipe.close()
            self.proc = self.pipe = None
        if self.bridge:
            kernel.TerminateProcess(self.bridge,0)
            kernel.WaitForSingleObject(wintypes.HANDLE(self.bridge),3000)
            kernel.CloseHandle(self.bridge)
        self.bridge = None
        self.bridge_pid = 0

    def tick(self):
        with self.lock:
            self._events()
            if self.closed or self.paused or self.alerting:
                self._stop()
                if self.paused:
                    self.in_conversation = False
                self.state = "paused" if self.paused else "announcing"
                self.phase = "paused" if self.paused else "speaking"
                return
            if self.proc and not self.proc.is_alive():
                exitcode = self.proc.exitcode
                self._stop()
                if exitcode:
                    logging.warning("Voice worker exited with code %s",exitcode)
                    self.restarts += 1
                    self.failures += 1
                    self.restart_at = time.monotonic()+min(30,2**min(self.failures-1,5))
                    self.state = "restarting"
                    self.phase = self.state
            if not self.proc and time.monotonic() >= self.restart_at:
                self.pipe, child = multiprocessing.Pipe(duplex=False)
                self.proc = multiprocessing.Process(target=voice_worker,
                    args=(child,self.database,self.in_conversation),daemon=True)
                self.proc.start()
                child.close()
                self.state = "starting"
                self.phase = self.state

    def set_paused(self, value):
        with self.lock:
            self._persist(value)
            self.restart_at = 0
            self.tick()
            return self.status()

    def status(self):
        with self.lock:
            return {"state":self.state,"phase":self.phase,"paused":self.paused,"voice_pid":self.proc.pid if self.proc else 0,
                    "bridge_pid":self.bridge_pid,"restarts":self.restarts,"host_pid":os.getpid()}

    def announce(self, callback, text):
        with self.lock:
            self.alerting = True
            self.tick()
        try:
            callback(text)
        finally:
            with self.lock:
                self.alerting = False
                self.tick()

    def close(self):
        with self.lock:
            self.closed = True
            self._stop()
