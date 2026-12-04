"""Local command routing shared by voice and text. SQL work commits before replying."""
import logging
import re
import sqlite3
import time

from core.schedule import display, parse_time
from tools.daily import Daily
from tools import memory, reminders, tasks


RECORD_NAME = r"(?:reminders?(?: list)?|tasks?(?: list| manager)?|to[- ]do list)"
RECORD_LIST = re.compile(
    r"(?:(?:list(?: out)?|show(?: me)?|read(?: out)?|tell me|check|view|pull up|"
    r"what(?:'s| is| are)?(?: in| on)?|do i have|which) )?"
    r"(?:(?:all|the|my|any|saved|current|upcoming|pending) )*"
    rf"(?P<records>{RECORD_NAME})"
    r"(?: (?:i have|do i have|are there|have i set|set|scheduled|(?:that )?i(?:'ve| have)? (?:set|saved)))?"
    r"(?: (?:for )?(?P<day>today|tomorrow))?"
)
RECORD_ACTION = re.compile(
    rf"^(?:list|show|read|check|view|update|edit|delete|cancel|complete|snooze)\b.*\b{RECORD_NAME}\b"
)
RECORD_QUESTION = re.compile(
    rf"^(?:what|which|how many|do i have|are there)\b.*\b(?:my {RECORD_NAME}|{RECORD_NAME} (?:do i|did i|have i|i))\b"
)


def organizer_query(text):
    query = re.sub(r"^(?:please|can you|could you|would you)\s+", "", text.lower())
    query = re.sub(r"\s*,?\s+please$", "", query)
    return " ".join(query.split())


def list_request(query):
    if query in {"weekly review", "what's on my list today", "what is on my list today", "today's tasks"}:
        return "tasks", "today" if "today" in query else "", "", query == "weekly review"
    match = RECORD_LIST.fullmatch(query)
    if not match:
        return None
    kind = "reminders" if match["records"].startswith("reminder") else "tasks"
    selection = next((word for word in ("upcoming", "pending") if word in query.split()), "")
    return kind, match["day"], selection, False


class Organizer:
    def __init__(self, store, brain, clock=time.time, nudge_limit=1, desktop=None, city=""):
        self.store, self.brain, self.clock = store, brain, clock
        self.pending = None
        self.recent_reminder = None
        self.desktop = desktop
        from core.brain import Brain
        from core.usage import Usage
        if isinstance(brain,Brain):
            brain.usage = Usage(store, {"Groq":brain.config.get("groq_daily_request_limit",1000),
                                        "Gemini":brain.config.get("gemini_daily_request_limit",40)})
        self.daily = Daily(self, city)
        self.nudge_limit = nudge_limit

    def confirm(self, question, action, *, also_accept=()):
        self.pending = (self.clock() + 90, action, also_accept)
        return question + " Say yes or no."

    def end_voice_session(self):
        self.pending = None
        self.recent_reminder = None
        if self.desktop:
            self.desktop.pending = None
            self.desktop.results = []
        self.brain.history.clear()

    def reply(self, text, emit=None):
        desktop_pending = None
        if self.desktop:
            desktop_pending, self.desktop.pending = self.desktop.pending, None
        original = text.strip()
        text = text.strip().rstrip(".!?").replace("’", "'")
        try:
            pending, self.pending = self.pending, None
            confirmation = text.lower()
            yes = confirmation in {"yes", "yes please", "confirm"} or bool(pending and confirmation in pending[2])
            no = confirmation in {"no", "cancel", "never mind"}
            creating_reminder = reminders.CREATE.fullmatch(text)
            query = organizer_query(text)
            listing = list_request(query)
            managed = RECORD_ACTION.search(query) or RECORD_QUESTION.search(query)
            if not (creating_reminder or listing or managed or ((pending or desktop_pending) and (yes or no))):
                daily = self.daily.handle(text)
                if daily is not None:
                    return daily
            with self.store.write() as db:
                now = self.clock()
                if text.lower() == "task check-in":
                    return "Hello, Mohit." + tasks.checkin(db, now, self.nudge_limit)
                if pending and now <= pending[0]:
                    if yes:
                        result = pending[1](db)
                        db.execute("INSERT INTO action_log(timestamp,tool,confirmed_by_user) VALUES(?,?,1)",
                                   (now, "confirmed command"))
                        return result
                    if no:
                        return "Cancelled."
                if listing:
                    kind, day, selection, weekly = listing
                    result = (reminders.listing(db, now, day=day, selection=selection)
                              if kind == "reminders" else tasks.listing(db, now, day=day, selection=selection,
                                                                       weekly=weekly))
                    db.execute("INSERT INTO action_log(timestamp,tool,confirmed_by_user) VALUES(?,?,0)",
                               (now, "list " + kind))
                    return result
                for name, handler in (("task", self.task), ("reminder", self.reminder), ("memory", self.memories)):
                    result = handler(db, text, now)
                    if result is not None:
                        db.execute("INSERT INTO action_log(timestamp,tool,confirmed_by_user) VALUES(?,?,0)", (now, name))
                        return result
            if managed:
                return "Which saved items do you mean? Try 'list reminders' or 'list tasks'."
        except (ValueError, OverflowError, OSError) as exc:
            return str(exc)
        except sqlite3.Error:
            logging.getLogger("jarvis").warning("Organizer database operation failed")
            return "I couldn't access the organizer database. Please try again."
        if self.desktop:
            result = self.desktop.handle(original.rstrip("?") if not original.lower().startswith(("delete ", "open ", "write clipboard ")) else original, desktop_pending)
            if result is not None:
                return result
        return self.brain.reply(text, emit) if emit else self.brain.reply(text)

    def memories(self, db, text, now):
        match = re.fullmatch(r"(?:remember(?: that)?|don't forget(?: that)?|save memory)\s+(.+)", text, re.I)
        lasting = re.match(r"(?:I prefer |my (?:favou?rite|birthday|name)\b)", text, re.I)
        update = re.fullmatch(r"update memory (\d+) to (.+)", text, re.I)
        if match or lasting or update:
            content, category, tags = memory.attributes(update[2] if update else match[1] if match else text)
            def save(conn):
                if update:
                    changed = conn.execute("UPDATE memories SET content=?,category=?,tags=?,updated_at=? WHERE id=?",
                                           (content, category, tags, now, update[1])).rowcount
                    return "Memory updated." if changed else "Memory not found."
                conn.execute("INSERT INTO memories(content,category,tags,created_at,updated_at) VALUES(?,?,?,?,?)",
                             (content, category, tags, now, now))
                return "Memory saved." if memory.sensitive(content) else f"Noted: {content}."
            if memory.sensitive(content):
                return self.confirm("This looks sensitive. Save it in the local, unencrypted database?", save)
            return save(db)
        query = re.fullmatch(r"(?:what do you remember(?: about)?|search memories(?: for)?|recall(?: memory)?|list memories)(?: (.+))?", text, re.I)
        if query:
            return memory.recall(db, query[1] or "", now)
        forget = re.fullmatch(r"forget (?:memory )?(.+)", text, re.I)
        if forget:
            target = forget[1]
            rows = (db.execute("SELECT * FROM memories WHERE id=?", (target,)).fetchall()
                    if target.isdecimal() else memory.search(db, target))
            if not rows:
                return "No matching memories."
            def remove(conn):
                count = sum(conn.execute("DELETE FROM memories WHERE id=? AND updated_at=?",
                                         (r["id"], r["updated_at"])).rowcount for r in rows)
                return f"Forgot {count} matching memories."
            return self.confirm("Forget " + "; ".join(f"memory {r['id']}" for r in rows) + "?", remove)
        if re.match(r"(?:where|what|when|who|which)\b.*\b(?:my|I)\b", text, re.I) and memory.search(db, text):
            return memory.recall(db, text, now)

    def task(self, db, text, now):
        add = re.fullmatch(r"add (?:a )?task\s*:?\s+(.+)", text, re.I)
        update = re.fullmatch(r"update task (\d+) to (.+)", text, re.I)
        if add or update:
            fields = tasks.fields(add[1] if add else update[2], now)
            if update:
                columns = ",".join(f"{k}=?" for k in fields)
                count = db.execute(f"UPDATE tasks SET {columns} WHERE id=?", (*fields.values(), update[1])).rowcount
                return "Task updated." if count else "Task not found."
            fields["created_at"] = now
            key = db.execute(f"INSERT INTO tasks({','.join(fields)}) VALUES({','.join('?' for _ in fields)})",
                             tuple(fields.values())).lastrowid
            return f"Added task {key}: {fields['title']}."
        change = re.fullmatch(r"(?:complete task |mark (?:the |task )?)(.+?)(?: as done)?", text, re.I)
        delete = re.fullmatch(r"delete task (.+)", text, re.I)
        if change or delete:
            target = (change or delete)[1]
            rows = (db.execute("SELECT * FROM tasks WHERE id=?", (target,)).fetchall() if target.isdecimal()
                    else db.execute("SELECT * FROM tasks WHERE instr(lower(title),lower(?))>0", (target,)).fetchall())
            if len(rows) != 1:
                return "Use the task number from 'list tasks'." if rows else "Task not found."
            row = rows[0]
            if delete:
                def remove(conn):
                    count = conn.execute("DELETE FROM tasks WHERE id=? AND title=?", (row["id"],row["title"])).rowcount
                    return "Task deleted." if count else "That task changed. Check the list again."
                return self.confirm(f"Delete task {row['id']}, {row['title']}?", remove)
            db.execute("UPDATE tasks SET status='done',completed_at=coalesce(completed_at,?) WHERE id=?", (now,row["id"]))
            return f"Completed task {row['id']}: {row['title']}."

    def reminder(self, db, text, now):
        if text.lower() in reminders.AT_THAT_TIME:
            row = db.execute("SELECT * FROM reminders WHERE id=? AND status='pending' AND due_at>?",
                             (self.recent_reminder, now)).fetchone()
            if row:
                return f"Reminder {row['id']} is set. I'll notify you at {display(row['due_at'])}."
            return "What time should I notify you? Try 'notify me in 30 seconds'."
        add = reminders.CREATE.fullmatch(text)
        if add:
            title, when = reminders.details(add[1] or "", now)
            def save(conn):
                if when.due <= self.clock():
                    return "That time has passed. Choose a future time."
                self.recent_reminder, message = reminders.create(conn, title, when, self.clock())
                return message
            if when.confirm:
                return self.confirm(f"Set this reminder for {display(when.due)}? {title}.", save,
                                    also_accept=reminders.AT_THAT_TIME)
            return save(db)
        change = re.fullmatch(r"(cancel|dismiss|acknowledge|snooze)(?: reminder)?(?: (\d+))?(?: (?:for |in )?(\d+|[a-z]+) (seconds?|minutes?|hours?|days?))?", text, re.I)
        if not change:
            return
        verb, key, amount, unit = change.groups()
        verb = verb.lower()
        if key:
            rows = db.execute("SELECT * FROM reminders WHERE id=? AND status IN ('pending','missed')", (key,)).fetchall()
        else:
            rows = db.execute("SELECT * FROM reminders WHERE status='missed' OR (status='pending' AND alerted_at IS NOT NULL)").fetchall()
        if len(rows) != 1:
            return "Specify the reminder number from 'list reminders'."
        row = rows[0]
        if verb == "snooze":
            when = parse_time(f"in {amount or '10'} {unit or 'minutes'}", now)
            db.execute("""UPDATE reminders SET due_at=?,status='pending',snooze_count=snooze_count+1,
                alerted_at=NULL,missed_reported=0,lease=NULL,lease_until=NULL WHERE id=?""", (when.due,row["id"]))
            return f"Snoozed reminder {row['id']} until {display(when.due)}."
        def finish(conn):
            status = "cancelled" if verb == "cancel" else "done"
            current = conn.execute("SELECT * FROM reminders WHERE id=? AND status IN ('pending','missed')", (row["id"],)).fetchone()
            if not current:
                return "That reminder has already been handled."
            if verb != "cancel":
                reminders.advance(conn, current, self.clock())
            conn.execute("UPDATE reminders SET status=?,lease=NULL,lease_until=NULL WHERE id=?", (status,row["id"]))
            return f"Reminder {row['id']} {status}."
        if verb == "cancel":
            return self.confirm(f"Cancel reminder {row['id']}, {row['text']}?", finish)
        return finish(db)
