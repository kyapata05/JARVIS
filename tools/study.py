import re
from datetime import datetime, timedelta
from difflib import SequenceMatcher


def add(db, body, now):
    topic = "general"
    tagged = re.match(r"\[([^\]]+)\]\s*(.+)", body)
    if tagged:
        topic, body = tagged.groups()
    cards = []
    for fact in body.split(";"):
        pair = re.split(r"\s*(?:=>|\|)\s*|\s+answer\s+", fact.strip(), maxsplit=1, flags=re.I)
        if len(pair) == 1:
            pair = re.split(r"\s+is\s+", fact.strip(), maxsplit=1, flags=re.I)
            if len(pair) == 2:
                pair[0] = "What is " + pair[0] + "?"
        if len(pair) != 2 or not all(s.strip() for s in pair):
            return "Give me a fact like 'the capital of Australia is Canberra', or a question followed by 'answer' and its answer."
        cards.append((pair[0].strip(), pair[1].strip(), topic.strip(), now))
    db.executemany("INSERT INTO study_items(question,answer,topic,due) VALUES(?,?,?,?)", cards)
    return f"Saved {len(cards)} study card{'s' if len(cards)!=1 else ''}."


def matches(guess, answer):
    def words(text):
        text = re.sub(r"^(?:i think (?:it is |it's )?|the answer is |it is |it's )", "", text.lower())
        return " ".join(w for w in re.findall(r"[\w'-]+", text) if w not in {"the","a","an"})
    a, b = words(guess), words(answer)
    if any(char.isdigit() for char in a+b) or {"not","never","no"}.intersection((a+" "+b).split()):
        return a == b
    return bool(a and b and (a == b or (min(len(a),len(b)) >= 5 and SequenceMatcher(None,a,b).ratio() >= .90)))


def current(db):
    return db.execute("SELECT s.* FROM quiz_queue q JOIN study_items s ON s.id=q.card ORDER BY q.position LIMIT 1").fetchone()


def progress(db, now):
    row = db.execute("SELECT count(*),coalesce(sum(rights),0),coalesce(sum(wrongs),0),count(CASE WHEN interval_days>=21 THEN 1 END) FROM study_items").fetchone()
    total, right, wrong, mastered = row
    days = {r[0] for r in db.execute("SELECT DISTINCT day FROM study_reviews")}
    day = datetime.fromtimestamp(now).date()
    if day.isoformat() not in days:
        day -= timedelta(days=1)
    streak = 0
    while day.isoformat() in days:
        streak += 1
        day -= timedelta(days=1)
    weak = db.execute("""SELECT topic FROM study_items GROUP BY topic HAVING sum(wrongs)>0
                         ORDER BY sum(wrongs)*1.0/sum(rights+wrongs) DESC LIMIT 1""").fetchone()
    accuracy = round(100*right/(right+wrong)) if right+wrong else 0
    return (f"{total} cards. {right} correct, {wrong} missed. Accuracy {accuracy} percent. "
            f"Study streak {streak} days. {mastered} mastered." + (f" Review {weak[0]} first." if weak else ""))


def handle(db, text, now):
    lower = text.lower()
    add_card = re.fullmatch(r"(?:help me memorize(?: this)?|add study (?:item|card))\s*[: ]\s*(.+)", text, re.I)
    if add_card:
        return add(db, add_card[1], now)
    if lower in {"study progress","quiz progress","my study progress"}:
        return progress(db, now)
    if lower in {"list study items","list study cards"}:
        return "; ".join(r[0] for r in db.execute("SELECT topic||': '||question FROM study_items ORDER BY id")) or "No study cards yet."
    if lower in {"stop quiz","end quiz"}:
        db.execute("DELETE FROM quiz_queue")
        return "Quiz stopped. Your grades are saved."
    start = re.fullmatch(r"(?:quiz me|start (?:a )?quiz|quick quiz|resume quiz)(?: on (.+))?", lower)
    card = current(db)
    if start:
        if card:
            return "Resuming your quiz. " + card["question"]
        rows = db.execute("""SELECT id FROM study_items WHERE due<=? AND (? IS NULL OR lower(topic)=?)
                             ORDER BY due,id LIMIT 5""", (now,start[1],start[1])).fetchall()
        if not rows:
            return "No cards due for this quiz. Say 'help me memorize this' to add a fact."
        db.executemany("INSERT INTO quiz_queue(position,card) VALUES(?,?)",enumerate(r[0] for r in rows))
        return current(db)["question"]
    if card:
        guess = re.sub(r"^answer\s+", "", text, flags=re.I)
        correct = matches(guess, card["answer"])
        if not correct and lower not in {"skip","i don't know","mark wrong","mark correct"} and not lower.startswith("answer "):
            # Let a learner judge a paraphrase instead of silently counting it wrong.
            return f"I have {card['answer']}. If your answer meant the same thing, say 'mark correct'; otherwise say 'mark wrong'."
        correct = correct or lower == "mark correct"
        interval = (1 if card["interval_days"] == 0 else 6 if card["interval_days"] == 1 else
                    round(card["interval_days"] * 2.5)) if correct else 0
        db.execute("UPDATE study_items SET rights=rights+?,wrongs=wrongs+?,interval_days=?,due=? WHERE id=?",
                   (int(correct),int(not correct),interval,now+(interval*86400 if correct else 600),card["id"]))
        db.execute("INSERT INTO study_reviews(day,card,correct) VALUES(?,?,?)",
                   (datetime.fromtimestamp(now).date().isoformat(),card["id"],int(correct)))
        db.execute("DELETE FROM quiz_queue WHERE card=?",(card["id"],))
        following = current(db)
        verdict = "Correct." if correct else f"The answer was {card['answer']}. We'll review it again soon."
        return verdict + (" Next: " + following["question"] if following else " Quiz complete. Your progress is saved.")
