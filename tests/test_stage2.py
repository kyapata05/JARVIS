import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

from core.brain import ROOT
from core.organizer import Organizer
from core.schedule import parse_time
from core.store import Store
from tools.reminders import Alerts


class OrganizerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "test.db")
        self.now = datetime(2026, 12, 4, 12).timestamp()
        self.brain = Mock()
        self.org = Organizer(self.store, self.brain, lambda: self.now)
        self.say = self.org.reply
        self.messages = []
        self.alerts = Alerts(self.store, self.messages.append, lambda: self.now)

    def test_memory_persistence_search_edit_delete_and_privacy(self):
        self.say("Remember that [places] my passport is in the blue drawer #travel")
        self.org = Organizer(Store(self.store.path), self.brain, lambda: self.now)
        self.say = self.org.reply
        self.assertIn("blue drawer", self.say("Where is my passport?"))
        self.assertIn("passport", self.say("search memories for travel"))
        self.say("update memory 1 to my passport is in the red drawer")
        self.assertIn("red drawer", self.say("what do you remember about passport"))
        self.assertIn("unencrypted", self.say("remember my password is abc"))
        self.say("no")
        self.assertIn("no matching", self.say("forget password").lower())
        self.assertIn("yes or no", self.say("forget passport"))
        self.say("yes")
        self.assertIn("don't have", self.say("list memories"))
        self.brain.reply.assert_not_called()

    def test_task_lifecycle(self):
        self.say("add task: finish report by Friday, high priority, project Studio, details send draft")
        for word in ("finish report", "high", "Studio", "send draft"):
            self.assertIn(word, self.say("what's on my list today?"))
        self.say("update task 1 to file report")
        self.assertIn("Completed", self.say("mark the report as done"))
        self.assertIn("done", self.say("weekly review"))
        self.say("delete task 1")
        self.say("yes")
        self.assertIn("No matching", self.say("weekly review"))

    def test_recurring_and_confirmations(self):
        self.assertIn("yes or no", self.say("remind me to review every Monday at 8"))
        self.assertEqual(self.say("list reminders"), "No reminders.")
        self.say("remind me every Monday at 8 to review")
        self.assertIn("weekly", self.say("yes"))
        self.now = datetime(2026, 12, 7, 8).timestamp()
        self.alerts.drain()
        self.assertIn("Reminder:", self.messages[-1])
        self.assertIn("Snoozed", self.say("snooze 10 minutes"))
        self.now += 600
        self.alerts.drain()
        self.say("dismiss reminder 1")
        self.assertIn("14 Dec", self.say("list reminders"))
        self.say("cancel reminder 2")
        self.say("yes")
        self.assertEqual(self.say("list reminders"), "No reminders.")

    def test_unacknowledged_repeat_and_return(self):
        self.say("remind me to stretch in 1 minute")
        for delay in (60, 299, 1, 300):
            self.now += delay
            self.alerts.drain()
        self.assertEqual(len(self.messages), 2)
        self.assertIn("again", self.messages[-1])
        self.alerts.drain(report_missed=True)
        self.assertIn("You missed", self.messages[-1])
        self.alerts.drain(report_missed=True)
        self.assertEqual(len(self.messages), 3)

    def test_delivery_claim_prevents_concurrent_alert_and_recovers_after_failure(self):
        self.say("remind me to stretch in 1 minute")
        self.now += 60
        other = Alerts(self.store, self.messages.append, lambda: self.now)
        def fail_delivery(message):
            self.assertFalse(other.deliver_one())
            raise OSError("interrupted delivery")
        self.alerts.notify = fail_delivery
        with self.assertRaises(OSError):
            self.alerts.deliver_one()
        self.now += 121
        self.assertTrue(other.deliver_one())
        self.assertIn("You missed a reminder", self.messages[0])
        self.assertFalse(other.deliver_one())

    def test_nudge_limit_survives_restart(self):
        self.say("add task: submit report by today")
        self.assertIn("due soon", self.say("good morning"))
        restarted = Organizer(Store(self.store.path), self.brain, lambda: self.now)
        self.assertNotIn("submit report", restarted.reply("task check-in"))

    def test_time_phrases(self):
        for phrase, day, hour in [("tomorrow at 9",5,9), ("next Friday morning",11,9),
                                  ("on the 5th",5,9), ("tomorrow at 9 pm",5,21)]:
            dt = datetime.fromtimestamp(parse_time(phrase, self.now).due)
            self.assertEqual((dt.day,dt.hour), (day,hour))
        self.assertEqual(parse_time("in twenty minutes", self.now).due, self.now + 1200)
        with self.assertRaises(ValueError):
            parse_time("tomorrow at 29:80", self.now)

    def test_short_reminder_accepts_natural_timing_and_notifies_once_at_due_time(self):
        answer = self.say("set reminder for the 30 sec from now")
        self.assertIn("Reminder 1 set", answer)
        self.assertIn("Reminder 1 is set", self.say("notify me at that time"))
        with self.store.write() as db:
            rows = db.execute("SELECT text,due_at FROM reminders").fetchall()
            self.assertEqual([tuple(row) for row in rows], [("Time's up", self.now + 30)])
        self.now += 29
        self.alerts.drain()
        self.assertEqual(self.messages, [])
        self.now += 1
        self.alerts.drain()
        self.alerts.drain()
        self.assertEqual(len(self.messages), 1)
        self.assertIn("Time's up", self.messages[0])

    def test_reminder_and_task_lookup_returns_only_saved_database_records(self):
        for command in ("list the reminder", "list the reminders", "what reminders do I have?",
                        "could you show me my reminders, please?"):
            self.assertEqual(self.say(command), "No reminders.")
        self.assertEqual(self.say("what's in my task manager?"), "No matching tasks.")
        self.say("notify me in 30 sec to check the kettle")
        self.say("add task: water the plant")
        self.assertIn("check the kettle", self.say("list the reminder"))
        self.assertNotIn("water the plant", self.say("list the reminder"))
        self.assertIn("water the plant", self.say("show me all my tasks"))
        self.assertNotIn("check the kettle", self.say("list tasks"))
        self.assertEqual(self.say("show reminders tomorrow"), "No reminders.")
        self.assertIn("list reminders", self.say("what did I say about my reminders last week"))
        self.brain.reply.assert_not_called()

    def test_notify_accepts_message_first_and_time_first(self):
        self.assertIn("check the kettle", self.say("Notify me to check the kettle 30 sec from now"))
        self.assertIn("stretch", self.say("Notify me in thirty seconds to stretch"))
        self.assertIn("drop the package", self.say("Remind me after 2 min to drop the package"))
        with self.store.write() as db:
            self.assertEqual([row[0] for row in db.execute("SELECT due_at FROM reminders ORDER BY id")],
                             [self.now + 30, self.now + 30, self.now + 120])

    def test_notify_me_at_that_time_only_confirms_a_pending_reminder(self):
        self.say("remind me tomorrow at 9")
        self.assertIn("Reminder 1 set", self.say("notify me at that time"))
        self.say("add task: a sample task")
        self.say("delete task 1")
        self.say("notify me at that time")
        self.assertIn("a sample task", self.say("list tasks"))


class RestartTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "isolated.db"
        self.cmd = [sys.executable, "-u", str(ROOT / "main.py"), "--text", "--database", str(self.db)]

    def launch(self, *commands):
        return subprocess.run(self.cmd, input="\n".join((*commands, "quit", "")),
                              text=True, capture_output=True, timeout=12, check=True).stdout

    def test_restart_recovers_future_and_announces_missed_once(self):
        out = self.launch("remind me to call the bank in 1 second", "remind me to pack in 2 hours")
        self.assertIn("Reminder 1 set", out)
        with closing(sqlite3.connect(self.db)) as db:
            due, = db.execute("SELECT due_at FROM reminders WHERE id=1").fetchone()
        time.sleep(max(0, due - time.time()) + 0.1)
        restarted = self.launch("list reminders")
        self.assertIn("You missed a reminder: call the bank", restarted)
        self.assertIn("2. pack", restarted)
        self.assertNotIn("You missed a reminder", self.launch("list reminders"))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT status FROM reminders ORDER BY id").fetchall(),
                             [("missed",), ("pending",)])

    def test_live_delivery_after_restart_while_waiting_for_input(self):
        self.launch("remind me to stretch in 2 hours")
        with subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as proc:
            try:
                # Start the test countdown after the relaunched app reaches input.
                # A slow process launch should not turn this into a missed-reminder test.
                self.assertIn("JARVIS text mode", proc.stdout.readline())
                with closing(sqlite3.connect(self.db)) as db:
                    db.execute("UPDATE reminders SET due_at=?", (time.time() + 1,))
                    db.commit()
                deadline = time.monotonic() + 12
                while time.monotonic() < deadline:
                    with closing(sqlite3.connect(self.db)) as db:
                        alerted, = db.execute("SELECT alerted_at FROM reminders").fetchone()
                    if alerted:
                        break
                    time.sleep(0.1)
                output, _ = proc.communicate("quit\n", timeout=5)
                self.assertIn("Reminder: stretch", output)
                self.assertNotIn("You missed", output)
            finally:
                if proc.poll() is None:
                    proc.kill()
