import json
import logging
import os
import operator
import re
import time
from core.live import stream_post
from collections import deque
from datetime import datetime
from pathlib import Path
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from core import gemini

ROOT = Path(__file__).resolve().parents[1]
log = logging.getLogger("jarvis")
NUMBERS = "zero one two three four five six seven eight nine ten".split()
OPS = {"plus": operator.add, "+": operator.add, "minus": operator.sub,
       "-": operator.sub, "times": operator.mul, "*": operator.mul}


def arithmetic(text):
    number = r"(\d{1,6}|" + "|".join(NUMBERS) + ")"
    match = re.fullmatch(r"(?:(?:what is|what's|calculate) )?" + number
                         + r"\s*(plus|minus|times|[+*-])\s*" + number,
                         text.lower().strip(" ?.！!").replace("’", "'"))
    if match:
        a, op, b = match.groups()
        def value(word):
            return int(word) if word.isdecimal() else NUMBERS.index(word)
        answer = OPS[op](value(a), value(b))
        return NUMBERS[answer].capitalize() + "." if 0 <= answer <= 10 else f"{answer}."


def groq_key():
    if os.getenv("GROQ_API_KEY"):
        return os.environ["GROQ_API_KEY"]
    path = ROOT / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "GROQ_API_KEY":
                return value.strip().strip("\"'")
    return ""


def post(url, payload, key=None):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    request = Request(url, data=json.dumps(payload).encode(), headers=headers)
    with urlopen(request, timeout=120 if not key else 15) as response:
        return json.load(response)


class Brain:
    def __init__(self, config):
        self.config = config
        self.prompt = (ROOT / "system_prompt.txt").read_text(encoding="utf-8")
        self.history = deque(maxlen=12)
        self.last_turn = self.cooldown = 0
        self.key = groq_key()
        self.usage = None

    def reply(self, text, emit=None):
        now = time.monotonic()
        if now - self.last_turn > self.config["session_idle_seconds"]:
            self.history.clear()
        self.last_turn = now
        turn = {"role": "user", "content": text}
        system = self.prompt.replace("{DATETIME}", datetime.now().astimezone().isoformat(
            timespec="minutes")).replace("{CITY}", self.config["city"] or "unspecified")
        messages = [{"role": "system", "content": system}, *self.history, turn]
        answer = arithmetic(text)
        if not answer:
            if self.config["provider"] == "gemini":
                answer, status = self.gemini_reply(messages, emit)
                if not answer:
                    return status
            else:
                answer = self.model_reply(messages, emit)
        if answer:
            self.history.extend([turn, {"role": "assistant", "content": answer}])
            return answer
        return "My conversation model is unavailable. Check Ollama or the free Groq key. Simple arithmetic still works."

    def gemini_reply(self, messages, emit):
        if time.monotonic() < self.cooldown:
            return "", "Gemini is rate limited. Try again shortly."
        try:
            key = gemini.api_key()
        except OSError:
            return "", "I couldn't read your Gemini key file."
        if not key:
            return "", "Gemini needs your API key. Set it from the JARVIS tray."
        record = self.usage.reserve("Gemini") if self.usage else None
        if self.usage and record is None:
            return "", "I've reached the daily JARVIS limit for Gemini."
        outcome = "failed"
        try:
            answer = gemini.generate(self.config.get("gemini_model", gemini.DEFAULT_MODEL), key, messages, emit)
            if not answer:
                return "", "Gemini didn't return a reply. Try rephrasing your question."
            outcome = "completed"
            log.info("Gemini reply received")
            return answer, ""
        except HTTPError as error:
            log.warning("Gemini HTTP %s", error.code)
            if error.code == 429:
                delay = error.headers.get("Retry-After", "")
                self.cooldown = time.monotonic() + (min(int(delay), 3600) if delay.isdecimal() else 60)
                return "", "Gemini's request limit was reached. Try again later."
            if error.code in {400, 401, 403, 404}:
                return "", "Gemini couldn't accept the request. Check the API key and model in Google AI Studio."
            return "", "Gemini is unavailable right now. Try again shortly."
        except (OSError, HTTPException, ValueError, TypeError, KeyError) as error:
            log.warning("Gemini request failed (%s)", type(error).__name__)
            return "", "I couldn't reach Gemini. Check your connection and try again."
        finally:
            if self.usage:
                self.usage.finish(record, outcome)

    def model_reply(self, messages, emit=None):
        def request(url, payload, key=None):
            record = self.usage.reserve("Groq" if key else "Ollama") if self.usage else None
            if self.usage and record is None:
                raise ValueError("Local daily request ceiling reached")
            try:
                if emit:
                    result = stream_post(url, payload, key, emit)
                else:
                    result = post(url, payload, key) if key else post(url, payload)
            except Exception:
                if self.usage:
                    self.usage.finish(record,"failed")
                raise
            if self.usage:
                self.usage.finish(record,"completed")
            return result
        failures = (OSError, HTTPException, ValueError, KeyError, IndexError, TypeError)
        if self.config["provider"] == "auto" and self.key and time.monotonic() >= self.cooldown:
            try:
                result = request("https://api.groq.com/openai/v1/chat/completions", {
                    "model": self.config["groq_model"], "messages": messages}, self.key)
                answer = result["choices"][0]["message"]["content"]
                if isinstance(answer, str) and answer.strip():
                    log.info("Groq reply received")
                    return answer.strip()
            except HTTPError as error:
                log.warning("Groq HTTP %s. Trying local inference.", error.code)
                if error.code == 429:
                    delay = error.headers.get("Retry-After", "60")
                    self.cooldown = time.monotonic() + (int(delay) if delay.isdecimal() else 60)
            except failures as error:
                log.warning("Groq request failed (%s). Trying local inference.", type(error).__name__)
        try:
            # Constrain the local model to the single field that may be spoken aloud.
            schema = {"type": "object", "properties": {"reply": {"type": "string"}},
                      "required": ["reply"], "additionalProperties": False}
            local_messages = list(messages)
            local_messages[0] = {"role": "system", "content": messages[0]["content"] +
                                 "\nReturn JSON. Put only your final spoken answer in reply. /no_think"}
            result = request("http://127.0.0.1:11434/api/chat", {
                "model": self.config["ollama_model"], "messages": local_messages,
                "format": schema, "stream": False, "think": False,
                "options": {"num_predict": 200, "temperature": 0.2}})
            answer = json.loads(result["message"]["content"])["reply"]
            if isinstance(answer, str):
                log.info("Ollama reply received")
                return answer.strip()
        except failures as error:
            log.warning("Ollama request failed (%s)", type(error).__name__)
            return None
