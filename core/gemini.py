"""Text-only Gemini client. Audio and Windows controls stay in the local process."""
import json
import os
import re
from pathlib import Path
from urllib.request import Request, urlopen

DEFAULT_MODEL = "gemini-3.1-flash-lite"
KEY_FILE = Path(__file__).resolve().parents[1] / ".env.gemini"
KEY_NAMES = ("GEMINI_API_KEY", "GOOGLE_API_KEY")


def key_from_file(path):
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return ""
    for line in lines:
        name, _, value = line.partition("=")
        if name.strip() in KEY_NAMES and (value := value.strip().strip("\"'")):
            return value
    return ""


def api_key():
    return (key_from_file(KEY_FILE)
            or next((value for name in KEY_NAMES if (value := os.getenv(name, "").strip())), "")
            or key_from_file(KEY_FILE.with_name(".env")))


def response_text(event):
    candidates = event.get("candidates", [])
    if not candidates:
        return "", False
    candidate = candidates[0]
    parts = candidate.get("content", {}).get("parts", [])
    text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
    return text, bool(candidate.get("finishReason"))


def generate(model, key, messages, emit=None):
    if not re.fullmatch(r"gemini-[A-Za-z0-9.-]+", model):
        raise ValueError("Invalid Gemini model name.")
    payload = {
        "systemInstruction": {"parts": [{"text": messages[0]["content"]}]},
        "contents": [{"role": "model" if m["role"] == "assistant" else "user",
                      "parts": [{"text": m["content"]}]} for m in messages[1:]],
        "generationConfig": {"maxOutputTokens": 300, "temperature": 0.4},
    }
    endpoint = "streamGenerateContent?alt=sse" if emit else "generateContent"
    request = Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:{endpoint}",
                      data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
    request.add_unredirected_header("x-goog-api-key", key)
    answer = ""
    try:
        with urlopen(request, timeout=15) as response:
            if not emit:
                return response_text(json.load(response))[0].strip()
            finished = False
            for line in response:
                if not line.startswith(b"data:"):
                    continue
                text, final = response_text(json.loads(line[5:]))
                if text:
                    if not answer:
                        text = text.lstrip()
                    answer += text
                    emit(text)
                finished |= final
            if answer and not finished:
                return answer + " My connection was interrupted."
    except (OSError, ValueError):
        if not answer:
            raise
        return answer + " My connection was interrupted."
    return answer.strip()
