"""Install or repair the project's private English speech runtime on the project drive."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
SPEECH = ROOT / "data" / "speech"
REPO = "Systran/faster-whisper-small.en"
VOICE = "en_US-joe-medium.onnx"
VOICE_HASH = "abf4b998e34045cbd00eaf050de2de620f81ded6eb8b85a24b022a1c2b3f08d2"


def setup_voice():
    directory = SPEECH / "voices"
    directory.mkdir(parents=True, exist_ok=True)
    base = "https://huggingface.co/rhasspy/piper-voices/resolve/0ca208a/en/en_US/joe/medium"
    for name in (VOICE, VOICE + ".json"):
        destination = directory / name
        if destination.exists():
            with destination.open("rb") as existing:
                if name != VOICE or hashlib.file_digest(existing, "sha256").hexdigest() == VOICE_HASH:
                    continue
        partial = directory / (name + ".download")
        with urlopen(f"{base}/{name}", timeout=120) as source, partial.open("wb") as output:
            shutil.copyfileobj(source, output)
        if name == VOICE:
            with partial.open("rb") as output:
                if hashlib.file_digest(output, "sha256").hexdigest() != VOICE_HASH:
                    raise ValueError(f"Download verification failed for {name}")
        else:
            json.loads(partial.read_bytes())
        partial.replace(destination)


def setup():
    temp = SPEECH / "temp"
    temp.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "TEMP":str(temp), "TMP":str(temp), "TMPDIR":str(temp)}
    subprocess.run([sys.executable,"-m","pip","install","--no-cache-dir","--only-binary=:all:",
                    "--upgrade","--target",str(SPEECH/"packages"),"-r",str(ROOT/"requirements.txt")],
                   env=env,check=True)
    base = "https://huggingface.co"
    with urlopen(base+"/api/models/"+REPO+"?blobs=true",timeout=30) as response:
        meta = json.load(response)
    dest = SPEECH / "small.en"
    dest.mkdir(exist_ok=True)
    for item in meta["siblings"]:
        name = item["rfilename"]
        if name not in {"model.bin","config.json","tokenizer.json","vocabulary.txt","preprocessor_config.json"}:
            continue
        path = dest / name
        def verified(candidate):
            if not candidate.exists() or candidate.stat().st_size != item["size"]:
                return False
            with candidate.open("rb") as f:
                if "lfs" in item:
                    return hashlib.file_digest(f,"sha256").hexdigest() == item["lfs"]["sha256"]
                return hashlib.sha1(f"blob {item['size']}\0".encode()+f.read()).hexdigest() == item["blobId"]
        if verified(path):
            continue
        partial = path.with_suffix(".download")
        with urlopen(f"{base}/{REPO}/resolve/{meta['sha']}/{name}",timeout=120) as response, partial.open("wb") as out:
            shutil.copyfileobj(response,out)
        if not verified(partial):
            raise ValueError(f"Download verification failed for {name}")
        partial.replace(path)
    setup_voice()
    print("Speech recognition and the local voice are ready. Run python main.py --audio-test.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voice-only", action="store_true", help="Install only the Piper voice")
    if parser.parse_args().voice_only:
        setup_voice()
    else:
        setup()
