import sqlite3
from contextlib import contextmanager
from pathlib import Path


SCHEMA = (
    """CREATE TABLE memories(id INTEGER PRIMARY KEY AUTOINCREMENT, content TEXT NOT NULL,
       category TEXT NOT NULL, tags TEXT NOT NULL, created_at REAL NOT NULL,
       updated_at REAL NOT NULL, last_used_at REAL)""",
    """CREATE TABLE tasks(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
       details TEXT DEFAULT '', priority TEXT DEFAULT 'normal', due_at REAL,
       project TEXT DEFAULT '', status TEXT DEFAULT 'pending', created_at REAL NOT NULL,
       completed_at REAL)""",
    """CREATE TABLE reminders(id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL,
       due_at REAL NOT NULL, anchor REAL NOT NULL, recurrence TEXT DEFAULT '',
       status TEXT DEFAULT 'pending', snooze_count INTEGER DEFAULT 0, created_at REAL NOT NULL,
       alerted_at REAL, missed_reported INTEGER DEFAULT 0, lease TEXT, lease_until REAL)""",
    "CREATE INDEX reminder_due ON reminders(status, due_at)",
    """CREATE TABLE action_log(id INTEGER PRIMARY KEY, timestamp REAL NOT NULL,
       tool TEXT NOT NULL, confirmed_by_user INTEGER NOT NULL)""",
)


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.write() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                for statement in SCHEMA:
                    db.execute(statement)
                db.execute("PRAGMA user_version = 1")
                version = 1
            if version == 1:
                db.execute("CREATE TABLE task_checkins(day TEXT PRIMARY KEY, count INTEGER NOT NULL)")
                db.execute("PRAGMA user_version = 2")
                version = 2
            if version == 2:
                statements = (
                    "ALTER TABLE reminders ADD COLUMN kind TEXT NOT NULL DEFAULT 'reminder'",
                    "CREATE TABLE notes(id INTEGER PRIMARY KEY, content TEXT NOT NULL, created_at REAL NOT NULL)",
                    "CREATE TABLE routines(name TEXT PRIMARY KEY,steps TEXT NOT NULL)",
                    """CREATE TABLE study_items(id INTEGER PRIMARY KEY,question TEXT NOT NULL,answer TEXT NOT NULL,
                          topic TEXT NOT NULL,due REAL NOT NULL,interval_days INTEGER DEFAULT 0,
                          rights INTEGER DEFAULT 0,wrongs INTEGER DEFAULT 0)""",
                    "CREATE TABLE quiz_queue(position INTEGER PRIMARY KEY,card INTEGER UNIQUE NOT NULL)",
                    "CREATE TABLE study_reviews(id INTEGER PRIMARY KEY,day TEXT NOT NULL,card INTEGER NOT NULL,correct INTEGER NOT NULL)",
                )
                for statement in statements:
                    db.execute(statement)
                db.executemany("INSERT INTO routines VALUES(?,?)", [
                    ("study mode",'["start focus timer for 25 minutes"]'),
                    ("work mode",'["open vs code","start focus timer for 25 minutes"]'),
                    ("wind down",'["set volume to 25","play music"]')])
                db.execute("PRAGMA user_version = 3")
                version = 3
            if version == 3:
                db.execute("CREATE TABLE usage_log(id INTEGER PRIMARY KEY, timestamp REAL NOT NULL,service TEXT NOT NULL,outcome TEXT NOT NULL)")
                db.execute("CREATE INDEX usage_day ON usage_log(service,timestamp)")
                db.execute("PRAGMA user_version = 4")
            elif version != 4:
                raise ValueError("This database requires a different JARVIS version.")

    @contextmanager
    def write(self):
        db = sqlite3.connect(self.path, timeout=8)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        finally:
            db.close()
