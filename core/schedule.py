"""Interpret local wall-clock requests and persist exact instants as Unix timestamps."""
import calendar
import re
from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class When:
    due: float
    repeat: str = ""
    confirm: bool = False


WEEK = tuple(day.lower() for day in calendar.day_name)
WORDS = dict(zip("one two three four five six seven eight nine ten eleven twelve".split(), range(1, 13)))
WORDS.update(a=1, an=1, fifteen=15, twenty=20, thirty=30, forty=40, sixty=60)
DATE = r"(?:today|tomorrow|(?:next |every )?(?:" + "|".join(WEEK) + r")|every day|on the \d{1,2}(?:st|nd|rd|th)|\d{4}-\d{2}-\d{2})"
UNIT_SECONDS = {
    "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
    "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
    "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
    "day": 86400, "days": 86400,
}
UNIT = r"(?:" + "|".join(UNIT_SECONDS) + r")"
AMOUNT = r"(?:" + "|".join(WORDS) + r"|\d{1,6})"
RELATIVE_START = rf"(?:(?:in|after|for)\s+(?:the\s+)?{AMOUNT}\s*{UNIT}\b|{AMOUNT}\s*{UNIT}\s+from now\b)"
START = re.compile(r"\b(?:" + RELATIVE_START + r"|at (?=\d|noon|midnight|"
                   + "|".join(word + r"\b" for word in list(WORDS)[:12]) + ")|" + DATE + r"\b)", re.I)


def display(stamp):
    return datetime.fromtimestamp(stamp).astimezone().strftime("%a %d %b %Y at %I:%M:%S %p %Z")


def day_bounds(now, day):
    start = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    if day == "tomorrow":
        start += timedelta(days=1)
    return start.timestamp(), (start + timedelta(days=1)).timestamp()


def parse_time(text, now, task=False):
    text = text.lower().strip(" .?!")
    for word, value in WORDS.items():
        text = re.sub(r"\b" + word + r"\b", str(value), text)
    moment = datetime.fromtimestamp(now)
    relative = re.fullmatch(rf"(?:(?:in|for|after)\s+)?(?:the\s+)?(\d{{1,6}})\s*({UNIT})(?:\s+from now)?", text)
    if relative:
        count, unit = relative.groups()
        if int(count) == 0:
            raise ValueError("Choose a time in the future.")
        return When(now + int(count) * UNIT_SECONDS[unit])
    match = re.fullmatch(r"(?P<day>" + DATE + r")?(?:\s*(?:at\s+)?(?P<clock>noon|midnight|morning|\d{1,2}(?::\d{2})?\s*(?:[ap]\.?m\.?)?))?", text)
    if not match or not any(match.groups()):
        raise ValueError("Try tomorrow at 10 AM, next Friday morning, or in 20 minutes.")
    day, clock = match.groups()
    date = moment.date()
    repeat = ""
    if day == "tomorrow":
        date += timedelta(days=1)
    elif day and day.split()[-1] in WEEK:
        offset = (WEEK.index(day.split()[-1]) - date.weekday()) % 7
        date += timedelta(days=offset or (7 if day.startswith("next ") else 0))
        repeat = "weekly" if day.startswith("every ") else ""
    elif day == "every day":
        repeat = "daily"
    elif day and day.startswith("on the"):
        target = int(re.search(r"\d+", day)[0])
        if not 1 <= target <= 31:
            raise ValueError("Choose a day from 1 to 31.")
        while True:
            if date.day <= target <= calendar.monthrange(date.year, date.month)[1]:
                date = date.replace(day=target)
                break
            date = (date.replace(day=28) + timedelta(days=4)).replace(day=1)
    elif day and day[0].isdigit():
        date = datetime.strptime(day, "%Y-%m-%d").date()
    uncertain = not clock or clock == "morning"
    if clock in (None, "morning", "noon", "midnight"):
        hour, minute = {None:(23,59) if task else (9,0), "morning":(9,0),
                        "noon":(12,0), "midnight":(0,0)}[clock]
    else:
        digits, minutes, suffix = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*([ap]m)?", clock.replace(".", "")).groups()
        hour, minute = int(digits), int(minutes or 0)
        if minute > 59 or hour > 23 or (suffix and not 1 <= hour <= 12):
            raise ValueError("That clock time is invalid.")
        if suffix:
            hour = hour % 12 + (12 if suffix == "pm" else 0)
        uncertain = not suffix and 1 <= hour <= 12
    local = datetime.combine(date, datetime.min.time()).replace(hour=hour, minute=minute)
    if local.timestamp() <= now and (not day or repeat or day in WEEK):
        local += timedelta(days=7 if repeat == "weekly" or day in WEEK else 1)
    if local.timestamp() <= now and not task:
        raise ValueError("That time has passed. Choose a future time.")
    return When(local.timestamp(), repeat, uncertain and not task)


def next_occurrence(anchor, repeat, now):
    local = datetime.fromtimestamp(anchor)
    days = 7 if repeat == "weekly" else 1
    elapsed = (datetime.fromtimestamp(now).date() - local.date()).days
    local += timedelta(days=max(1, elapsed // days) * days)
    if local.timestamp() <= now:
        local += timedelta(days=days)
    return local.timestamp()
