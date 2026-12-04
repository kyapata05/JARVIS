"""Authenticated loopback dashboard. Column names come exclusively from these definitions."""
import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path

# Table, display columns, editable text column. Existing command handlers own task and reminder transitions.
VIEWS = {
    "Tasks": ("tasks",("id","title","status","priority","due_at"),"title"),
    "Reminders": ("reminders",("id","text","status","due_at","recurrence"),"text"),
    "Memories": ("memories",("id","content","category","tags"),"content"),
    "Notes": ("notes",("id","content","created_at"),"content"),
    "Study": ("study_items",("id","question","answer","topic","rights","wrongs","due"),"question"),
    "Usage": ("usage_log",("id","timestamp","service","outcome"),None),
    "Actions": ("action_log",("id","timestamp","tool","confirmed_by_user"),None),
}


class Dashboard:
    def __init__(self, store, directory):
        self.store, self.dir = store, Path(directory)

    def rows(self, view, page):
        table,fields,edit = VIEWS[view]
        with closing(sqlite3.connect(self.store.path)) as db:
            data = db.execute(f"SELECT {','.join(fields)} FROM {table} ORDER BY id DESC LIMIT 51 OFFSET ?",(page*50,)).fetchall()
        return {"columns":fields,"editable":edit,"rows":[dict(zip(fields,row)) for row in data[:50]],"more":len(data)>50}

    def change(self, request):
        table,fields,edit = VIEWS[request["view"]]
        row = request["row"]
        if not edit or not isinstance(row,dict) or set(row)!=set(fields):
            raise ValueError("This record cannot be changed.")
        with self.store.write() as db:
            old = db.execute(f"SELECT {','.join(fields)} FROM {table} WHERE id=?",(row["id"],)).fetchone()
            if not old or dict(old)!=row:
                raise ValueError("This record changed. Refresh and try again.")
            if request["op"] == "edit":
                value = request["value"].strip()
                if not value or len(value)>4000:
                    raise ValueError("Enter between 1 and 4000 characters.")
                db.execute(f"UPDATE {table} SET {edit}=? WHERE id=?",(value,row["id"]))
                if table=="memories":
                    db.execute("UPDATE memories SET updated_at=unixepoch() WHERE id=?",(row["id"],))
            elif request["op"]=="delete" and request.get("confirmed") is True:
                if table=="reminders" and old["status"]=="pending" and db.execute("SELECT lease FROM reminders WHERE id=?",(row["id"],)).fetchone()[0]:
                    raise ValueError("This reminder is being delivered. Try again shortly.")
                if table=="study_items":
                    db.execute("DELETE FROM quiz_queue WHERE card=?",(row["id"],))
                    db.execute("DELETE FROM study_reviews WHERE card=?",(row["id"],))
                db.execute(f"DELETE FROM {table} WHERE id=?",(row["id"],))
            else:
                raise ValueError("Confirmation required.")
            db.execute("INSERT INTO action_log(timestamp,tool,confirmed_by_user) VALUES(unixepoch(),?,1)",
                       ("dashboard "+request["op"]+" "+table,))
        return {"message":"Saved."}

    def backup(self):
        folder = self.dir/"backups"
        folder.mkdir(exist_ok=True)
        stem = datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:6]
        dest = folder/(stem+".db")
        with closing(sqlite3.connect(self.store.path)) as src, closing(sqlite3.connect(dest)) as copy:
            src.backup(copy)
            copy.row_factory = sqlite3.Row
            tables = [r[0] for r in copy.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            export = {t:[dict(r) for r in copy.execute('SELECT * FROM "'+t.replace('"','""')+'"')] for t in tables}
        (folder/(stem+".json")).write_text(json.dumps(export,ensure_ascii=False,indent=2),encoding="utf-8")
        return {"message":"Backup and JSON export saved in "+str(folder)}
