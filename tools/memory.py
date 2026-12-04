import re

STOP = set("a an is are i me my your you the in on to for of that where what do does did about remember keep kept put tell stored it and like".split())


def search(db, query):
    words = set(re.findall(r"\w+", query.lower())) - STOP
    ranked = []
    for row in db.execute("SELECT * FROM memories ORDER BY updated_at DESC,id DESC"):
        terms = set(re.findall(r"\w+", " ".join(row[k] for k in ("content","category","tags")).lower()))
        score = len(words & terms)
        if score or not query:
            ranked.append((score, row))
    return [row for _, row in sorted(ranked, key=lambda hit: -hit[0])]


def attributes(text):
    tags = re.findall(r"(?:^|\s)#(\w+)", text)
    text = re.sub(r"(?:^|\s)#\w+", "", text).strip()
    category = "preferences" if re.search(r"\b(prefer|favorite|favourite|like)\b", text, re.I) else "facts"
    match = re.match(r"\[(people|places|preferences|facts|work|health)\]\s*", text, re.I)
    if match:
        category, text = match[1].lower(), text[match.end():].strip()
    if not text:
        raise ValueError("What would you like me to remember?")
    return text, category, ",".join(tags)


def sensitive(text):
    return re.search(r"\b(?:password|passcode|pin|secret|api key|credit card|debit card|cvv)\b|(?:\d[ -]?){13,19}", text, re.I)


def recall(db, query, now):
    rows = search(db, query)
    db.executemany("UPDATE memories SET last_used_at=? WHERE id=?", [(now, r["id"]) for r in rows])
    return "; ".join(f"{r['id']}. {r['content']}" for r in rows) or "I don't have a matching memory."
