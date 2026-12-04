"""Validate and save a Gemini key without echoing it or placing it in shell history."""
import getpass
import json
import re
import sys
import tempfile
import warnings
from urllib.error import HTTPError

from core import gemini
from core.brain import ROOT


def save_key(key):
    # Replace only the Gemini-specific secret file and leave any other keys intact.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=ROOT,
                                     prefix=".env.gemini.", delete=False) as target:
        target.write("GEMINI_API_KEY=" + key + "\n")
        temp = ROOT / target.name
    try:
        temp.replace(gemini.KEY_FILE)
    finally:
        temp.unlink(missing_ok=True)


def main():
    print("Create a key in a Free Tier project without billing at https://aistudio.google.com/app/apikey")
    if not sys.stdin.isatty():
        print("Run this in a local Windows terminal so the key can be entered privately.")
        return 1
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            key = getpass.getpass("Paste your Gemini API key (hidden), then press Enter: ").strip()
    except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
        return 1
    if not re.fullmatch(r"[A-Za-z0-9_.~-]{20,512}", key):
        print("That does not look like an API key.")
        return 1
    config = json.loads((ROOT / "config.yaml").read_text(encoding="utf-8-sig"))
    try:
        reply = gemini.generate(config.get("gemini_model", gemini.DEFAULT_MODEL), key, [
            {"role": "system", "content": "Reply with the single word Ready."},
            {"role": "user", "content": "Connection test."},
        ])
        if not reply:
            print("Gemini returned no text. The prior key is still in place.")
            return 1
        save_key(key)
    except HTTPError as error:
        print(f"Gemini returned HTTP {error.code}. Check the key, model access and quota in Google AI Studio.")
        return 1
    except (OSError, ValueError, KeyError):
        print("Setup could not complete. Check your connection and access to the JARVIS folder.")
        return 1
    print("Gemini responded and the key is saved. JARVIS will pick it up on your next request.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
