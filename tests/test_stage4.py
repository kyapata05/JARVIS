import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import Mock, patch

from core.brain import ROOT
from core.organizer import Organizer
from core.store import Store


class Stage4Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name)/"stage4.db"
        self.cmd = [sys.executable,"-u",str(ROOT/"main.py"),"--database",str(self.db),"--text"]

    def launch(self,*commands):
        return subprocess.run(self.cmd,input="\n".join((*commands,"quit","")),text=True,capture_output=True,
                              timeout=10,check=True).stdout

    def test_quiz_resumes_and_keeps_review_schedule_after_process_restart(self):
        first = self.launch("help me memorize this: [geography] the capital of Australia is Canberra; the capital of France is Paris",
                            "quiz me on geography","Canberra","quiz progress")
        self.assertIn("1 correct, 0 missed",first)
        second = self.launch("resume quiz","Paris","quiz progress","quiz me on geography")
        self.assertIn("Resuming your quiz. What is the capital of France?",second)
        self.assertIn("2 correct, 0 missed",second)
        self.assertIn("No cards due",second)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT min(interval_days),count(*) FROM study_items WHERE due>?",(time.time(),)).fetchone(),(1,2))

    def test_focus_alert_while_idle_and_overdue_at_restart(self):
        with subprocess.Popen(self.cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) as p:
            try:
                p.stdin.write("start a focus timer for 2 seconds\n"); p.stdin.flush()
                deadline = time.monotonic()+10
                while time.monotonic()<deadline:
                    if self.db.exists():
                        with closing(sqlite3.connect(self.db)) as db:
                            if db.execute("PRAGMA user_version").fetchone()[0]>=3 and db.execute("SELECT 1 FROM reminders WHERE kind='focus' AND status='done'").fetchone():
                                break
                    time.sleep(.1)
                out,_ = p.communicate("quit\n",timeout=5)
                self.assertIn("Your focus timer has ended.",out)
            finally:
                if p.poll() is None: p.kill()
        self.launch("start focus timer for 1 second")
        time.sleep(1.1)
        self.assertIn("Your focus timer has ended.",self.launch("focus status"))
        self.assertNotIn("Your focus timer has ended.",self.launch("focus status"))

    def test_notes_routines_and_briefing(self):
        self.launch("note this down: meeting in room seven","create a routine called sprint that start focus timer for 2 minutes")
        results = self.launch("search notes for seven","run sprint","focus status","good morning")
        self.assertIn("meeting in room seven",results)
        self.assertIn("Focus timer started for 2 minutes",results)
        self.assertIn("Focus ends at",results)
        self.assertIn("Good morning",results)
        self.assertIn("Use up to eight",self.launch("create a routine called bad that delete file settings.txt"))

    def test_weak_answer_waits_for_grade_and_wrong_returns_soon(self):
        session = Organizer(Store(self.db),Mock())
        session.reply("help me memorize this: water freezes at | zero degrees Celsius")
        session.reply("quiz me")
        self.assertIn("mark correct",session.reply("at freezing point"))
        self.assertIn("0 correct, 0 missed",session.reply("quiz progress"))
        self.assertIn("Quiz complete",session.reply("mark wrong"))
        self.assertIn("0 correct, 1 missed",session.reply("study progress"))
