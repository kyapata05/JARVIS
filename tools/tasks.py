import re
from datetime import datetime, timedelta
from core.schedule import day_bounds, display, parse_time


def checkin(db, now, limit):
    day = datetime.fromtimestamp(now).date().isoformat()
    count = db.execute("SELECT count FROM task_checkins WHERE day=?", (day,)).fetchone()
    if limit <= 0 or count and count[0] >= limit:
        return ""
    row = db.execute("""SELECT * FROM tasks WHERE status='pending' AND due_at<=?
                        ORDER BY due_at,id LIMIT 1""", (now + 86400,)).fetchone()
    if not row:
        return ""
    db.execute("""INSERT INTO task_checkins VALUES(?,1) ON CONFLICT(day)
                  DO UPDATE SET count=count+1""", (day,))
    status = "overdue" if row["due_at"] < now else "due soon"
    return f" Your task {row['title']} is {status}."


def fields(text, now):
    parts = [part.strip() for part in text.split(",")]
    title = parts.pop(0)
    values = {}
    due = re.search(r"\s+by\s+(.+)$", title, re.I)
    if due:
        values["due_at"] = parse_time(due[1], now, task=True).due
        title = title[:due.start()].strip()
    for part in parts:
        priority = re.fullmatch(r"(low|normal|medium|high) priority", part, re.I)
        if priority:
            values["priority"] = priority[1].lower()
        elif part.lower().startswith(("project ", "details ")):
            key, value = part.split(" ", 1)
            values[key.lower()] = value
        else:
            title += ", " + part
    if not title:
        raise ValueError("What is the task title?")
    return {"title": title, **values}


def listing(db, now, *, day=None, selection="", weekly=False):
    start, end = day_bounds(now, day)
    rows = db.execute("SELECT * FROM tasks ORDER BY due_at IS NULL,due_at,id").fetchall()
    lines = []
    for r in rows:
        if r["status"] == "done":
            if not weekly or r["completed_at"] < now - 7 * 86400:
                continue
        elif day and (r["due_at"] is None or r["due_at"] >= end
                      or day == "tomorrow" and r["due_at"] < start):
            continue
        elif selection == "upcoming" and (r["due_at"] is None or r["due_at"] < now):
            continue
        status = r["status"]
        if status == "pending" and r["due_at"] is not None and r["due_at"] < now:
            status = "overdue"
        line = f"{r['id']}. {r['title']} ({status}, {r['priority']} priority)"
        if r["due_at"] is not None:
            line += f" due {display(r['due_at'])}"
        for key in ("project", "details"):
            if r[key]:
                line += f", {key} {r[key]}"
        lines.append(line)
    return "; ".join(lines) or "No matching tasks."
