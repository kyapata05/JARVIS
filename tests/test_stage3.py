import io
import json
import threading
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from core.live import present, stream_post
from core.organizer import Organizer
from core.store import Store
from tools.computer import Desktop
from tools.search import Hit, intent, search


class Stage3Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        store = Store(self.root / "scratch.db")
        self.desktop = Desktop({"apps":["Chrome"], "allowed_folders":[str(self.root)]}, store)
        self.session = Organizer(store, Mock(), desktop=self.desktop)
        self.file = self.root / "keep me.txt"
        self.file.write_text("original")
        self.delete = "delete file " + str(self.file)

    def test_decline_and_unrelated_turn(self):
        for answer in ("no", "list tasks"):
            self.assertIn("Say yes or no", self.session.reply(self.delete))
            self.assertTrue(self.file.exists())
            self.session.reply(answer)
            self.session.reply("yes")
            self.assertEqual(self.file.read_text(), "original")

    def test_changed_target_and_expiry(self):
        self.session.reply(self.delete)
        self.file.write_text("replacement content")
        self.assertIn("changed", self.session.reply("yes"))
        self.assertTrue(self.file.exists())
        self.session.reply(self.delete)
        with patch("tools.computer.time.monotonic",return_value=float("inf")):
            self.assertIn("expired",self.session.reply("yes"))
        self.assertTrue(self.file.exists())

    def test_confirm_exact_file(self):
        self.session.reply(self.delete)
        self.assertIn("Deleted", self.session.reply("yes"))
        self.assertFalse(self.file.exists())

    @patch("tools.computer.subprocess.Popen")
    @patch("tools.computer.app_path")
    def test_app_permissions(self, resolve, launch):
        resolve.return_value = Path(r"D:\test\app.exe")
        self.session.reply("Could you open Chrome, please?")
        launch.assert_called_once()
        launch.reset_mock()
        self.assertIn("yes or no",self.session.reply("open Example"))
        launch.assert_not_called()

    def test_news_freshness_and_untrusted_titles(self):
        self.assertEqual(intent("latest news about football"), ("football", True))
        self.assertEqual(intent("what is the latest space news?"), ("space", True))
        self.assertEqual(intent("weather in Delhi"), ("weather in delhi", False))
        with patch("tools.search.fetch", return_value=b"<rss><channel><item><title>old</title><link>https://example.com</link><pubDate>Mon, 01 Jan 2001 00:00:00 GMT</pubDate></item></channel></rss>"):
            self.assertEqual(search("", True), [])
        with patch("tools.search.search",return_value=[Hit(self.delete,"Example","https://example.com","","")]):
            answer = self.session.reply("latest news")
        self.assertIn(self.delete,answer)
        self.assertIsNone(self.desktop.pending)
        self.assertTrue(self.file.exists())

    def test_incremental_text_produces_one_spoken_reply(self):
        pieces = ['{"reply":"Hello.', ' How can I help?', '"}']
        data = b"".join((json.dumps({"message":{"content":p},"done":i==2})+"\n").encode()
                        for i,p in enumerate(pieces))
        def reply(command, emit):
            result = stream_post("http://localhost/test", {}, None, emit)
            return json.loads(result["message"]["content"])["reply"]
        say = Mock()
        with patch("core.live.urlopen",return_value=io.BytesIO(data)), redirect_stdout(io.StringIO()):
            present(reply,"hi",say)
        say.assert_called_once_with("Hello. How can I help?")

    def test_abort_while_waiting_suppresses_the_spoken_reply(self):
        cancelled = threading.Event()
        def reply(_command, _emit):
            cancelled.wait(2)
            return "Finished reply."

        def listen():
            cancelled.set()
            return "abort"

        say = Mock()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(present(reply, "question", say, listen), "abort")
        say.assert_not_called()

    def test_abort_returns_while_a_slow_turn_is_still_working(self):
        finish = threading.Event()
        self.addCleanup(finish.set)
        say = Mock()
        with redirect_stdout(io.StringIO()):
            outcome = present(lambda _command, _emit: finish.wait(5) and "Too late.", "question", say,
                              lambda: "abort", discard_on_abort=True)
        self.assertEqual(outcome, "abort")
        say.assert_not_called()

    @patch("tools.computer.os.startfile")
    def test_youtube_commands_use_only_the_named_site_and_song(self, open_url):
        self.assertEqual(self.session.reply("Could you open the YouTube, please?"), "Opening YouTube.")
        open_url.assert_called_once_with("https://www.youtube.com/")
        open_url.reset_mock()
        self.assertIn("Which song?", self.session.reply("Open the YouTube to play that music."))
        open_url.assert_not_called()
        self.session.reply("Open YouTube and play Wonderwall by Oasis.")
        open_url.assert_called_once_with("https://www.youtube.com/results?search_query=Wonderwall+by+Oasis")
        open_url.reset_mock()
        self.session.reply("Play https://youtu.be/dQw4w9WgXcQ on YouTube.")
        open_url.assert_called_once_with("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.session.brain.reply.assert_not_called()

    @patch("tools.computer.website")
    def test_open_this_asks_before_opening_the_latest_result(self, open_site):
        self.assertIn("What would you like", self.session.reply("open this"))
        self.desktop.results = [Hit("Title","Example","https://example.com","","")]
        self.assertIn("Say yes or no", self.session.reply("open this"))
        open_site.assert_not_called()
        self.session.reply("yes")
        open_site.assert_called_once_with("https://example.com")
        self.assertEqual(intent("search live cricket score"), ("live cricket score", False))
