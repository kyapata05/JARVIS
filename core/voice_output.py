"""Render local speech as PCM for the interruptible Windows audio bridge."""
import base64
import io
import logging
import json
import subprocess
import sys
import wave
from functools import lru_cache

from core.transcription import ASSETS


@lru_cache(maxsize=1)
def load_voice():
    packages = str(ASSETS / "packages")
    if packages not in sys.path:
        sys.path.insert(0, packages)
    from piper import PiperVoice
    return PiperVoice.load(ASSETS / "voices" / "en_US-joe-medium.onnx")


def render(text):
    voice = load_voice()
    audio = io.BytesIO()
    with wave.open(audio, "wb") as output:
        voice.synthesize_wav(" ".join(text.split()), output)
        milliseconds = round(output.getnframes() * 1000 / output.getframerate())
    return base64.b64encode(audio.getvalue()).decode("ascii"), milliseconds


def render_disposable(text, backend):
    return subprocess.run([sys.executable, "-m", "core.chat_audio"], cwd=ASSETS.parents[1],
                          input=json.dumps({"text": text, "backend": backend}).encode(),
                          capture_output=True, check=True, timeout=40,
                          creationflags=subprocess.CREATE_NO_WINDOW).stdout


class VoiceOutput:
    def __init__(self, backend):
        self.backend = backend

    def speak(self, talk, process, text):
        if self.backend == "piper":
            try:
                pcm, millis = render(text)
            except Exception as error:
                logging.getLogger("jarvis").warning("Piper voice unavailable (%s); using Windows speech",
                                                     type(error).__name__)
                self.backend = "windows"
            else:
                return talk(process, "speak-wave", f"{millis}:{pcm}")
        return talk(process, "speak", text)
