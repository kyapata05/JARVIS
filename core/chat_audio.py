"""Generate a WAV in a disposable process so the desktop host stays small."""
import base64
import json
import subprocess
import sys

from core.voice_output import render
from main import speech_command


def main():
    request = json.load(sys.stdin)
    text = request["text"]
    if request["backend"] == "piper":
        try:
            pcm, _ = render(text)
            sys.stdout.buffer.write(base64.b64decode(pcm))
            return
        except Exception:
            pass
    result = subprocess.check_output(speech_command() + ["-Sample"], input=text.encode("utf-8"),
                                     creationflags=subprocess.CREATE_NO_WINDOW, timeout=25)
    sys.stdout.buffer.write(base64.b64decode(result))


if __name__ == "__main__":
    main()
