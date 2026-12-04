"""Keep speech on the UI thread while slow network and model calls run in parallel."""
import json
import queue
import re
import threading
from urllib.request import Request, urlopen


def visible_reply(raw):
    # Decode only complete JSON escapes from the reply field as Ollama generates it.
    match = re.match(r'^\s*\{\s*"reply"\s*:\s*"((?:[^"\\]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*)', raw)
    if not match:
        return ""
    return json.loads('"' + match[1] + '"').rstrip()


def stream_post(url, payload, key, emit):
    headers = {"Content-Type":"application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    request = Request(url, data=json.dumps({**payload, "stream":True}).encode(), headers=headers)
    raw = shown = ""
    complete = False
    try:
        with urlopen(request, timeout=15 if key else 120) as response:
            for line in response:
                line = line.decode().strip()
                if key:
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        complete = True
                        break
                    choices = json.loads(data).get("choices", [])
                    if not choices:
                        continue
                    raw += choices[0]["delta"].get("content") or ""
                    current = raw.strip()
                else:
                    event = json.loads(line)
                    if "error" in event:
                        raise ValueError("Local model stream failed")
                    raw += event["message"]["content"]
                    current = visible_reply(raw)
                    complete = event.get("done", False)
                if len(current) > len(shown) and current.startswith(shown):
                    emit(current[len(shown):])
                    shown = current
                if complete:
                    break
        if not complete:
            raise ValueError("Incomplete model stream")
        answer = raw.strip() if key else json.loads(raw)["reply"].strip()
    except (OSError, ValueError, KeyError, TypeError):
        if not shown:
            raise
        answer = shown + " My connection was interrupted."
    return ({"choices":[{"message":{"content":answer}}]} if key else
            {"message":{"content":json.dumps({"reply":answer})}})


def present(reply, command, say=None, listen_for_abort=None, *, discard_on_abort=False):
    events = queue.Queue()
    def work():
        try:
            result = reply(command, lambda part: events.put(("part", part)))
            events.put(("done", result))
        except Exception as error:
            events.put(("error", error))
    threading.Thread(target=work, daemon=True, name="conversation-turn").start()
    seen = ""
    aborted = False

    def next_event():
        nonlocal aborted
        while listen_for_abort and not aborted:
            try:
                return events.get(timeout=0.05)
            except queue.Empty:
                aborted = listen_for_abort() == "abort"
                if aborted and discard_on_abort:
                    return "aborted", ""
        return events.get()

    try:
        event = events.get(timeout=0.30)
    except queue.Empty:
        print("JARVIS: One moment.", flush=True)
        event = next_event()
    print("JARVIS: ", end="", flush=True)
    while True:
        kind, value = event
        if kind == "aborted":
            print(flush=True)
            return "abort"
        if kind == "error":
            print(flush=True)
            raise value
        if kind == "done":
            tail = value[len(seen):] if value.startswith(seen) else value
            print(tail, flush=True)
            if aborted:
                return "abort"
            return say(value.strip()) if say and value.strip() else None
        print(value, end="", flush=True)
        seen += value
        event = next_event()
