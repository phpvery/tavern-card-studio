# -*- coding: utf-8 -*-
"""Unit tests for AI request helpers in server.py."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import server


class ServerHelperTests(unittest.TestCase):
    def test_opencode_go_base_is_kept(self):
        url = "https://opencode.ai/inference/go/openai/v1"
        self.assertEqual(server._normalize_ai_base(url), url)
        self.assertEqual(server._normalize_ai_base(url + "/chat/completions"), url)
        self.assertEqual(server._normalize_ai_base(url + "/"), url)

    def test_session_header_only_when_valid(self):
        sid = "123e4567-e89b-12d3-a456-426614174000"
        headers = server._ai_headers("sk-test", stream=True, session_id=sid)
        self.assertEqual(headers["x-opencode-session"], sid)
        self.assertTrue(headers["User-Agent"].startswith("TavernCardStudio/"))
        self.assertEqual(headers["Accept"], "text/event-stream")
        self.assertNotIn("x-opencode-session", server._ai_headers("sk-test", stream=True))
        self.assertNotIn("x-opencode-session", server._ai_headers("sk-test", session_id="bad session id"))
        self.assertNotIn("x-opencode-session", server._ai_headers("sk-test", session_id="short"))

    def test_temperature_can_be_omitted(self):
        messages = [{"role": "user", "content": "hi"}]
        normal = server._build_chat_payload({"model": "kimi-k3", "temperature": 0.7, "maxTokens": 512}, messages, True)
        self.assertAlmostEqual(normal["temperature"], 0.7)
        self.assertEqual(normal["max_tokens"], 512)
        self.assertTrue(normal["stream"])

        omitted = server._build_chat_payload(
            {"model": "kimi-k3", "temperature": 0.7, "maxTokens": 512, "omitTemperature": True}, messages, True
        )
        self.assertNotIn("temperature", omitted)
        self.assertEqual(omitted["max_tokens"], 512)

    def test_chat_payload_validation(self):
        with self.assertRaises(ValueError):
            server._build_chat_payload({"model": ""}, [{"role": "user", "content": "hi"}], True)
        with self.assertRaises(ValueError):
            server._build_chat_payload({"model": "m"}, [], True)
        payload = server._build_chat_payload(
            {"model": " m ", "maxTokens": 999999, "temperature": 9, "topP": 0.9, "omitTemperature": True},
            [{"role": "tool", "content": "x"}, {"role": "user", "content": "hi"}],
            False,
        )
        self.assertEqual(payload["model"], "m")
        self.assertEqual(payload["max_tokens"], 32768)
        self.assertEqual(payload["messages"][0]["role"], "user")
        self.assertEqual(payload["top_p"], 0.9)
        self.assertFalse(payload["stream"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
