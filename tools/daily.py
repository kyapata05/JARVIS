import json
import re
from datetime import datetime, timedelta
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

from core.schedule import parse_time
from tools import study, tasks


def weather(city):
    if not city:
        return ""
    def get(url, params):
        with urlopen(url+"?"+urlencode(params),timeout=3) as response:
            return json.load(response)
    try:
        place = get("https://geocoding-api.open-meteo.com/v1/search", {"name":city,"count":1})["results"][0]
        reading = get("https://api.open-meteo.com/v1/forecast", {"latitude":place["latitude"],
                      "longitude":place["longitude"],"current":"temperature_2m,precipitation"})["current"]
        return f" {place['name']} is {reading['temperature_2m']} degrees Celsius" + (", with precipitation." if reading["precipitation"] else ".")
    except (OSError,ValueError,LookupError,TypeError):
        return " Weather is unavailable."


def briefing(db, now, limit):
    local = datetime.fromtimestamp(now)
    tomorrow = (local.replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1)).timestamp()
    start = local.replace(hour=0,minute=0,second=0,microsecond=0).timestamp()
    rows = db.execute("SELECT title,due_at FROM tasks WHERE status='pending' AND due_at<? ORDER BY due_at", (tomorrow,)).fetchall()
    upcoming = db.execute("SELECT text,due_at FROM reminders WHERE status='pending' AND kind='reminder' AND due_at>=? AND due_at<? ORDER BY due_at", (now,tomorrow)).fetchall()
    due = db.execute("SELECT count(*) FROM study_items WHERE due<=?",(now,)).fetchone()[0]
    overdue = sum(r["due_at"] < now for r in rows)
    result = f"Good morning, Mohit. It's {local:%A, %d %B, %I:%M %p}. {sum(r['due_at']>=start for r in rows)} tasks due today, {overdue} overdue."
    nudge = tasks.checkin(db,now,limit)
    result += nudge if len(nudge)<85 else nudge[:81]+"..."
    if upcoming:
        r = upcoming[0]
        result += f" Next reminder at {datetime.fromtimestamp(r['due_at']):%I:%M %p}: {r['text'][:60]}."
    return result + (f" {due} study cards due. Say 'quiz me' to start." if due else "")


def focus(db, text, now):
    current = db.execute("SELECT * FROM reminders WHERE kind='focus' AND status='pending'").fetchone()
    if text.lower() == "focus status":
        return f"Focus ends at {datetime.fromtimestamp(current['due_at']):%I:%M:%S %p}." if current else "No focus timer running."
    if text.lower() in {"stop focus timer","cancel focus timer"}:
        db.execute("UPDATE reminders SET status='cancelled' WHERE kind='focus' AND status='pending'")
        return "Focus timer stopped." if current else "No focus timer running."
    natural = re.fullmatch(r"(?:start|set) (?:a )?([\w ]+?)[ -](second|minute|hour)s? focus timer",text,re.I)
    if natural:
        text = f"start focus timer for {natural[1]} {natural[2]}s"
    match = re.fullmatch(r"(?:start (?:a )?)?(?:focus(?: timer| session)?|pomodoro)(?: for (.+))?", text, re.I)
    if match:
        if current:
            return "A focus timer is already running. Say 'focus status' or 'stop focus timer'."
        duration = match[1] or "25 minutes"
        due = parse_time("in "+duration,now).due
        db.execute("INSERT INTO reminders(text,due_at,anchor,created_at,kind) VALUES(?,?,?,?, 'focus')",
                   ("Your focus timer has ended. Time for a break.",due,due,now))
        return f"Focus timer started for {duration}. I'll tell you when it ends."


def notes(db, text, now):
    save = re.fullmatch(r"(?:note this down|take a note|save note|note)\s*[:,. ]\s*(.+)", text,re.I)
    if save:
        db.execute("INSERT INTO notes(content,created_at) VALUES(?,?)",(save[1],now))
        return "Note saved."
    find = re.fullmatch(r"search notes(?: for)? (.+)",text,re.I)
    if find or text.lower() in {"read my notes","list notes","read my notes from yesterday","read my notes from today"}:
        where, args = "", ()
        if find:
            where,args = "WHERE instr(lower(content),lower(?))>0",(find[1],)
        elif "from" in text.lower():
            start = datetime.fromtimestamp(now).replace(hour=0,minute=0,second=0,microsecond=0)
            if text.lower().endswith("yesterday"):
                start -= timedelta(days=1)
            where,args = "WHERE created_at>=? AND created_at<?",(start.timestamp(),(start+timedelta(days=1)).timestamp())
        rows = db.execute("SELECT content,created_at FROM notes "+where+" ORDER BY created_at DESC,id DESC LIMIT 10",args)
        return "; ".join(f"{datetime.fromtimestamp(r[1]):%d %b %H:%M}: {r[0]}" for r in rows) or "No matching notes."


class Daily:
    def __init__(self, organizer, city=""):
        self.org, self.city = organizer, city

    def handle(self, text):
        now = self.org.clock()
        lower = text.lower()
        with self.org.store.write() as db:
            if lower in {"good morning","morning briefing"}:
                report = briefing(db,now,self.org.nudge_limit)
            else:
                for handler in (focus, notes):
                    answer = handler(db,text,now)
                    if answer is not None:
                        return answer
                daily = re.fullmatch(r"(?:schedule (?:a )?daily quiz|quiz me daily) at (.+)",text,re.I)
                if daily:
                    return self.org.reminder(db, "remind me every day at "+daily[1]+" to start my daily quiz",now)
                create = re.fullmatch(r"create (?:a )?routine (?:called )?(.+?) that (?:does )?(.+)",text,re.I)
                if create:
                    name = create[1].strip().lower()
                    steps = [s.strip() for s in re.split(r"\s+(?:and then|then|and(?= (?:open|start|set|play|pause)))\s+|;",create[2],flags=re.I)]
                    verbs = {"opens":"open","starts":"start","sets":"set","plays":"play","pauses":"pause"}
                    steps = [re.sub(r"^(opens|starts|sets|plays|pauses)\b",lambda m:verbs[m[0].lower()],s,flags=re.I) for s in steps]
                    if not all(self.valid(s) for s in steps) or len(steps)>8:
                        return "Use up to eight steps: an allowed app, a volume, music playback, or a focus timer."
                    def save(conn):
                        conn.execute("INSERT OR REPLACE INTO routines(name,steps) VALUES(?,?)",(name,json.dumps(steps)))
                        return f"Saved routine {name}."
                    if db.execute("SELECT 1 FROM routines WHERE name=?",(name,)).fetchone():
                        return self.org.confirm(f"Replace routine {name}?",save)
                    return save(db)
                if lower == "list routines":
                    return ", ".join(r[0] for r in db.execute("SELECT name FROM routines ORDER BY name"))
                name = lower.removeprefix("run routine ").removeprefix("run ")
                routine = db.execute("SELECT steps FROM routines WHERE name=?",(name,)).fetchone()
                if not routine:
                    return study.handle(db,text,now)
                steps = json.loads(routine[0])
        if lower in {"good morning","morning briefing"}:
            return report + weather(self.city)
        urls = [step[14:] for step in steps if step.lower().startswith("play playlist ")]
        if urls:
            if not self.org.desktop:
                return "Desktop playback is unavailable."
            return self.org.desktop.ask("Run this routine and open " + ", ".join(urls) + "?",
                                        lambda: self.run_steps(steps))
        return self.run_steps(steps)

    def run_steps(self, steps):
        completed = []
        for step in steps:
            if not self.valid(step):
                return "Routine stopped. Check the app allowlist."
            if step.lower().startswith("start focus"):
                with self.org.store.write() as db:
                    outcome = focus(db,step,self.org.clock())
            elif step.lower().startswith("play playlist "):
                from tools.computer import website
                outcome = website(step[14:])
            else:
                outcome = self.org.desktop.handle(step,None) if self.org.desktop else None
            if outcome is None or not outcome.startswith(("Opening ","Volume updated","Media command sent","Focus timer started")):
                return " ".join(completed + [outcome or "Routine step unavailable.", "Routine stopped."])
            completed.append(outcome)
        return " ".join(completed)

    def valid(self, step):
        step = step.lower()
        if step.startswith("play playlist "):
            url = step[14:]
            parsed = urlsplit(url)
            return parsed.scheme == "https" and bool(parsed.hostname) and not parsed.username and not any(c.isspace() for c in url)
        if step.startswith("open "):
            return self.org.desktop is not None and step[5:] in self.org.desktop.apps
        if step in {"play music","pause music","next track"}:
            return True
        if re.fullmatch(r"set volume to (?:100|[0-9]{1,2})(?: percent|%)?",step):
            return True
        if step.startswith("start focus timer for "):
            try:
                parse_time("in "+step[22:],self.org.clock())
                return True
            except ValueError:
                pass
        return False
