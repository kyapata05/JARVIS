import json
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from core.brain import Brain, ROOT, arithmetic
from main import voice_loop


class VoiceLoopTests(unittest.TestCase):
    def setUp(self):
        self.brain = Brain(json.loads((ROOT / "config.yaml").read_text()))
        self.brain.config["provider"] = "auto"
        self.brain.key = "test-only"

    def test_arithmetic_recognizer_forms(self):
        for text in ["What’s two plus two?", "What is 2 + 2?", "calculate two times two"]:
            self.assertEqual(arithmetic(text), "Four.")
        self.assertIsNone(arithmetic("What is two plus two hundred?"))

    @patch("builtins.print")
    @patch("main.subprocess.Popen")
    @patch("main.exchange")
    def test_wake_reply_follow_up_and_idle(self, exchange, popen, _print):
        # Stop the loop at the next idle wait, as if the user pressed Ctrl+C.
        exchange.side_effect = ["Hey Jarvis", "", "two plus two", "",
                                "three times two", "", "", KeyboardInterrupt]
        with self.assertRaises(KeyboardInterrupt):
            voice_loop(self.brain)
        calls = [call.args[1:] for call in exchange.call_args_list]
        self.assertEqual(calls, [("wake",), ("chime",), ("command",),
                                 ("speak", "Four."), ("follow",),
                                 ("speak", "Six."), ("follow",), ("wake",)])
        popen.return_value.__enter__.return_value.terminate.assert_called_once()

    @patch("builtins.print")
    @patch("main.subprocess.Popen")
    @patch("main.exchange")
    def test_bare_wake_stays_active_through_silence_until_abort(self, exchange, _popen, _print):
        exchange.side_effect = ["Jarvis", "", "", "", KeyboardInterrupt]
        recognizer = Mock()
        recognizer.wake.side_effect = lambda packet: packet
        commands = iter(["two plus two", "", "three plus three", "abort"])
        def listen(seconds, *, chime, on_phase, check_abort):
            self.assertEqual(seconds, float("inf"))
            self.assertTrue(callable(check_abort))
            on_phase("listening")
            command = next(commands)
            if command:
                on_phase("working")
            return command

        recognizer.listen.side_effect = listen
        transitions = []
        phases = []
        def show_conversation(active):
            transitions.append(active)
            if not active:
                self.assertNotIn(("speak", "Back to standby."),
                                 [call.args[1:] for call in exchange.call_args_list])

        with self.assertRaises(KeyboardInterrupt):
            voice_loop(self.brain, recognizer=recognizer, on_conversation=show_conversation,
                       on_phase=phases.append)
        self.assertEqual(transitions, [True, False])
        self.assertEqual(phases, ["waiting", "preparing", "listening", "working", "speaking",
                                 "listening", "working", "speaking", "listening", "working",
                                 "speaking", "waiting"])
        self.assertEqual([call.args[1:] for call in exchange.call_args_list],
                         [("wake-audio",), ("speak", "Four."), ("speak", "Six."),
                          ("speak", "Back to standby."), ("wake-audio",)])
        self.assertTrue(recognizer.listen.call_args_list[0].kwargs["chime"])
        self.assertFalse(recognizer.listen.call_args_list[1].kwargs["chime"])

    @patch("builtins.print")
    @patch("main.subprocess.Popen")
    @patch("main.exchange")
    def test_abort_can_exit_the_speech_worker_to_release_memory(self, exchange, popen, _print):
        exchange.side_effect = ["Jarvis", ""]
        recognizer = Mock()
        recognizer.wake.return_value = "Jarvis"
        recognizer.listen.return_value = "abort"

        voice_loop(self.brain, recognizer=recognizer, on_conversation=lambda active: not active)

        self.assertEqual([call.args[1:] for call in exchange.call_args_list],
                         [("wake-audio",), ("speak", "Back to standby.")])
        popen.return_value.__enter__.return_value.terminate.assert_called_once()

    @patch("core.brain.post")
    def test_rate_limit_routes_current_and_next_turn_to_local(self, post):
        local = {"message": {"content": '{"reply":"Local answer."}'}}
        post.side_effect = [HTTPError("", 429, "", {"Retry-After": "60"}, None), local, local]
        self.assertEqual(self.brain.reply("Hello"), "Local answer.")
        self.assertEqual(self.brain.reply("Again"), "Local answer.")
        self.assertEqual(sum("groq.com" in c.args[0] for c in post.call_args_list), 1)
        self.assertIn({"role": "user", "content": "Hello"}, post.call_args.args[1]["messages"])

    @patch("core.brain.post", side_effect=ConnectionRefusedError)
    def test_local_mode_and_missing_provider(self, post):
        self.brain.config["provider"] = "local"
        self.assertIn("unavailable", self.brain.reply("Hello"))
        self.assertEqual(post.call_count, 1)
        self.assertIn("127.0.0.1", post.call_args.args[0])
        self.assertEqual(self.brain.reply("two plus two"), "Four.")

    @patch("core.brain.post")
    def test_free_provider_uses_prompt_and_discards_expired_history(self, post):
        post.return_value = {"choices": [{"message": {"content": "Hello, Mohit."}}]}
        self.brain.history.append({"role": "user", "content": "Expired"})
        self.assertEqual(self.brain.reply("Good evening"), "Hello, Mohit.")
        url, payload, key = post.call_args.args
        self.assertEqual(url, "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual(key, "test-only")
        self.assertEqual(len(payload["messages"]), 2)
        self.assertIn("unspecified", payload["messages"][0]["content"])
        self.assertEqual(payload["messages"][1]["content"], "Good evening")
