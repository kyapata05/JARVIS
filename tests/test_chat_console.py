import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from core.brain import ROOT
from core.chat_console import ChatConsole
from core.store import Store
from tools.search import Hit


class ChatConsoleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "example.txt").write_text("sample", encoding="utf-8")
        config = json.loads((ROOT / "config.yaml").read_text(encoding="utf-8"))
        config["allowed_folders"] = [str(root)]
        self.chat = ChatConsole(Store(root / "test.db"), config)
        self.tab = str(uuid.uuid4())

    def test_file_cards_and_local_audio_text(self):
        result = self.chat.reply(self.tab, "find files for example")
        self.assertEqual(result["cards"][0]["kind"], "file")
        self.assertEqual(result["cards"][0]["title"], "example.txt")
        kind, spoken, _ = self.chat.resource(result["speech"])
        self.assertEqual(kind, "speech")
        self.assertIn("1 matching file", spoken)
        # A local response must not carry forward the previous turn's cards.
        self.assertEqual(self.chat.reply(self.tab, "two plus two")["cards"], [])

    @patch("tools.computer.website")
    @patch("core.brain.Brain.reply", return_value="No pending action.")
    def test_confirmation_cannot_cross_tabs(self, _brain, website):
        result = self.chat.reply(self.tab, "open website https://example.com/")
        self.assertTrue(result["confirm"])
        self.chat.reply(str(uuid.uuid4()), "yes")
        website.assert_not_called()
        self.chat.reply(self.tab, "yes")
        website.assert_called_once_with("https://example.com/")

    @patch("tools.computer.search.search")
    def test_search_source_cards_and_follow_up(self, search):
        search.return_value = [Hit("Example headline", "Example News", "https://example.com", "Context", "04 Dec")]
        result = self.chat.reply(self.tab, "search the web for headlines")
        self.assertEqual(result["cards"][0]["source"], "Example News")
        self.assertTrue(self.chat.reply(self.tab, "open this")["confirm"])
        self.assertEqual(self.chat.reply(self.tab, "no")["message"], "Cancelled.")

    @patch("tools.computer.windows")
    def test_only_a_confirmed_screenshot_gets_an_inline_preview(self, windows):
        root = self.chat.store.path.parent
        def capture(action, destination):
            self.assertEqual(action, "screenshot")
            Path(destination).write_bytes(b"test PNG fixture")

        windows.side_effect = capture
        with patch("tools.computer.ROOT", root), patch("core.chat_console.ROOT", root):
            prompt = self.chat.reply(self.tab, "take a screenshot")
            self.assertTrue(prompt["confirm"])
            self.assertEqual(prompt["cards"], [])
            windows.assert_not_called()
            card = self.chat.reply(self.tab, "yes")["cards"][0]
            self.assertEqual(card["kind"], "image")
            self.assertNotIn("path", card)
            kind, path, _ = self.chat.resource(card["ref"])
            self.assertEqual(kind, "image")
            self.assertEqual(path.read_bytes(), b"test PNG fixture")
