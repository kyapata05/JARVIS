import logging
import re
import sqlite3
import threading
import time
import uuid
from collections import deque

from core.schedule import START, day_bounds, display, next_occurrence, parse_time

CREATE = re.compile(r"(?:(?:please|can you|could you)\s+)?"
                    r"(?:remind me|notify me|alert me|set (?:a )?reminder)(?:[:\s]+(.*))?", re.I)
AT_THAT_TIME = {"notify me at that time", "notify me ad that time",
                "remind me at that time", "alert me at that time"}
DEFAULT_TITLE = "Time's up"


class Notifications:
    """Share recent alerts with the tray and Chat Console without replaying the speech."""
    def __init__(self):
        self.events = deque(maxlen=16)
        self.lock = threading.Lock()
        self.latest = 0

    def add(self, message):
        with self.lock:
            self.latest += 1
            self.events.append({"id": self.latest, "message": message})

    def since(self, after):
        with self.lock:
            return {"latest": self.latest, "items": [event for event in self.events if event["id"] > after]}


def details(body, now):
    # First accept a time by itself, then split named reminders into subject and time.
    body = re.sub(r"^(?:to|for)\s+", "", body.strip(), flags=re.I)
    start = START.search(body)
    if not start or start.start() == 0 or body[:start.start()].strip().lower() == "the":
        try:
            return DEFAULT_TITLE, parse_time(body, now)
        except ValueError:
            if not start:
                raise ValueError("When should I notify you? Try 'notify me in 30 seconds'.") from None
        split = re.split(r"\s+(?:to|for)\s+", body, maxsplit=1, flags=re.I)
        if len(split) == 2:
            timing, title = split
            return title, parse_time(timing, now)
    title = body[:start.start()].strip(" ,")
    return title or DEFAULT_TITLE, parse_time(body[start.start():], now)


def create(db, text, when, now):
    row = db.execute("INSERT INTO reminders(text,due_at,anchor,recurrence,created_at) VALUES(?,?,?,?,?)",
                     (text, when.due, when.due, when.repeat, now))
    repeat = f", repeating {when.repeat}" if when.repeat else ""
    return row.lastrowid, f"Reminder {row.lastrowid} set for {display(when.due)}{repeat}. {text}."


def advance(db, row, now):
    if row["recurrence"]:
        due = next_occurrence(row["anchor"], row["recurrence"], now)
        db.execute("INSERT INTO reminders(text,due_at,anchor,recurrence,created_at) VALUES(?,?,?,?,?)",
                   (row["text"], due, due, row["recurrence"], now))
        db.execute("UPDATE reminders SET recurrence='' WHERE id=?", (row["id"],))


def listing(db, now, *, day=None, selection=""):
    rows = db.execute("SELECT * FROM reminders WHERE status IN ('pending','missed') ORDER BY due_at,id").fetchall()
    if selection:
        rows = [row for row in rows if row["status"] == "pending"
                and (selection != "upcoming" or row["due_at"] >= now)]
    if day:
        start, end = day_bounds(now, day)
        rows = [row for row in rows if start <= row["due_at"] < end]
    return "; ".join(f"{r['id']}. {r['text']}, {display(r['due_at'])}, {r['status']}"
                     + (f", {r['recurrence']}" if r["recurrence"] else "") for r in rows) or "No reminders."


class Alerts:
    """Claim durably, notify outside the transaction, then record successful delivery."""
    def __init__(self, store, notify, clock=time.time):
        self.store, self.notify, self.clock = store, notify, clock
        self.started = clock()
        self.stop = threading.Event()
        self.thread = None

    def deliver_one(self, missed_only=False):
        now = self.clock()
        token = uuid.uuid4().hex
        with self.store.write() as db:
            row = db.execute("""SELECT * FROM reminders WHERE (lease_until IS NULL OR lease_until<=?)
                AND ((NOT ? AND status='pending' AND due_at<=? AND (alerted_at IS NULL OR alerted_at<=? OR alerted_at<?))
                OR (? AND status='missed' AND missed_reported=0)) ORDER BY due_at,id LIMIT 1""",
                (now, missed_only, now, now - 300, self.started, missed_only)).fetchone()
            if not row:
                return False
            db.execute("UPDATE reminders SET lease=?,lease_until=? WHERE id=?", (token, now + 120, row["id"]))
        second = row["alerted_at"] is not None
        missed = row["status"] == "missed" or (row["due_at"] < self.started or now - row["due_at"] > 60) and not second
        # After an interrupted session, report overdue, previously unacknowledged alerts.
        missed |= second and row["alerted_at"] < self.started
        prefix = "You missed a reminder" if missed else "Reminder again" if second else "Reminder"
        message = f"{prefix}: {row['text']}. It was due {display(row['due_at'])}. Reminder {row['id']}."
        focus = row["kind"] == "focus"
        self.notify(row["text"] if focus else message)
        with self.store.write() as db:
            if not db.execute("SELECT 1 FROM reminders WHERE id=? AND lease=?", (row["id"], token)).fetchone():
                return True
            if focus:
                db.execute("UPDATE reminders SET status='done' WHERE id=?", (row["id"],))
            elif missed or second:
                db.execute("UPDATE reminders SET status='missed',missed_reported=? WHERE id=?", (int(missed), row["id"]))
                advance(db, row, now)
            else:
                db.execute("UPDATE reminders SET alerted_at=? WHERE id=?", (now, row["id"]))
            db.execute("UPDATE reminders SET lease=NULL,lease_until=NULL WHERE id=?", (row["id"],))
        return True

    def drain(self, report_missed=False):
        if report_missed:
            while not self.stop.is_set() and self.deliver_one(missed_only=True):
                pass
        while not self.stop.is_set() and self.deliver_one():
            pass

    def start(self):
        self.drain(report_missed=True)
        def poll():
            while not self.stop.wait(1):
                try:
                    self.drain()
                except (OSError, sqlite3.Error, RuntimeError):
                    logging.getLogger("jarvis").warning("Reminder delivery will retry")
        self.thread = threading.Thread(target=poll, daemon=True, name="reminder-clock")
        self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=2)
