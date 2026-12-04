"""Local chat sessions and explicitly generated display artifacts."""
import re
import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from core.brain import Brain, ROOT
from core.organizer import Organizer
from tools.computer import Desktop


@dataclass
class ChatSession:
    organizer: Organizer
    last_used: float
    lock: threading.Lock = field(default_factory=threading.Lock)


class ChatConsole:
    def __init__(self, store, config):
        self.store = store
        self.config = config
        self.lock = threading.Lock()
        self.sessions = OrderedDict()
        self.resources = OrderedDict()

    def session(self, session_id):
        if not isinstance(session_id, str) or not re.fullmatch(r"[\da-f-]{36}", session_id):
            raise ValueError("Open a new chat from the JARVIS tray.")
        now = time.monotonic()
        with self.lock:
            session = self.sessions.pop(session_id, None)
            if not session or now - session.last_used > 1800:
                desktop = Desktop(self.config, self.store)
                organizer = Organizer(self.store, Brain(self.config), desktop=desktop,
                                      nudge_limit=self.config.get("task_nudges_per_day", 1),
                                      city=self.config["city"])
                session = ChatSession(organizer, now)
            session.last_used = now
            self.sessions[session_id] = session
            if len(self.sessions) > 8:
                self.sessions.popitem(last=False)
            return session

    def remember(self, kind, data):
        ref = secrets.token_urlsafe(24)
        with self.lock:
            self.resources[ref] = (kind, data, time.monotonic() + 1800)
            if len(self.resources) > 64:
                self.resources.popitem(last=False)
        return ref

    def resource(self, ref):
        with self.lock:
            entry = self.resources.get(ref)
        return entry if entry and entry[2] > time.monotonic() else None

    def reply(self, session_id, text):
        session = self.session(session_id)
        with session.lock:
            organizer = session.organizer
            desktop = organizer.desktop
            desktop.presentation = []
            message = organizer.reply(text)
            cards = []
            for card in desktop.presentation:
                if card["kind"] == "image":
                    path = Path(card["path"]).resolve()
                    if path.is_relative_to(ROOT / "data" / "screenshots") and path.suffix == ".png":
                        ref = self.remember("image", path)
                        cards.append({"kind": "image", "title": card["title"], "ref": ref})
                else:
                    cards.append(card)
            # File paths and search links are already visible in cards. Read a short intro instead.
            spoken = message
            if cards and cards[0]["kind"] == "file":
                spoken = f"I found {len(cards)} matching files. They're on your screen."
            if cards and cards[0]["kind"] == "image":
                spoken = "I saved the screenshot. You can see it on your screen."
            return {"message": message, "cards": cards, "confirm": bool(organizer.pending or desktop.pending),
                    "speech": self.remember("speech", spoken[:2400]) if spoken.strip() else ""}
