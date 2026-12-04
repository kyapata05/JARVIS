import io
import json
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from core import gemini
from core.brain import Brain, ROOT


class GeminiTests(unittest.TestCase):
    def setUp(self):
        config = json.loads((ROOT / "config.yaml").read_text(encoding="utf-8"))
        config["provider"] = "gemini"
        self.brain = Brain(config)

    @patch("core.brain.post")
    @patch("core.gemini.api_key", return_value="")
    def test_missing_key_keeps_local_commands_and_never_falls_back(self, key, post):
        self.assertEqual(self.brain.reply("two plus two"), "Four.")
        key.assert_not_called()
        self.assertIn("API key", self.brain.reply("Tell me a joke"))
        post.assert_not_called()

    @patch("core.brain.post")
    @patch("core.gemini.api_key", return_value="test-key")
    @patch("core.gemini.generate")
    def test_quota_has_no_ollama_fallback(self, generate, _key, post):
        generate.side_effect = HTTPError("https://example.com", 429, "", {"Retry-After": "60"}, None)
        self.brain.usage = Mock()
        self.brain.usage.reserve.return_value = 42
        self.assertIn("request limit", self.brain.reply("Tell me a joke"))
        self.assertIn("rate limited", self.brain.reply("Try again"))
        generate.assert_called_once()
        self.brain.usage.reserve.assert_called_once_with("Gemini")
        self.brain.usage.finish.assert_called_once_with(42, "failed")
        post.assert_not_called()

    @patch("core.gemini.api_key", return_value="test-key")
    @patch("core.gemini.urlopen")
    def test_stream_payload_and_final_reply(self, urlopen, _key):
        def event(text, **options):
            return {"candidates": [{"content": {"parts": [{"text": text, "thought": options.pop("thought", False)}]},
                                    **options}]}

        events = [event("hidden", thought=True), event("Here is "), event("a joke.", finishReason="STOP")]
        urlopen.return_value = io.BytesIO(b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events))
        chunks = []
        self.assertEqual(self.brain.reply("Tell me a joke", chunks.append), "Here is a joke.")
        self.assertEqual("".join(chunks), "Here is a joke.")
        request = urlopen.call_args.args[0]
        self.assertIn("generativelanguage.googleapis.com", request.full_url)
        self.assertIn(":streamGenerateContent?alt=sse", request.full_url)
        self.assertNotIn("test-key", request.full_url)
        self.assertEqual(request.get_header("X-goog-api-key"), "test-key")
        payload = json.loads(request.data)
        self.assertEqual(payload["contents"], [{"role": "user", "parts": [{"text": "Tell me a joke"}]}])
        self.assertNotIn("tools", payload)
