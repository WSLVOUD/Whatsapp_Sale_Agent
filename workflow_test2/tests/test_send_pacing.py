"""Phase 35 · AI 长消息发送前停 20 秒。"""
import asyncio
import os
import sys
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import send_pacing  # noqa: E402


class TestSendPacing(unittest.TestCase):
    def test_word_count_ignores_punctuation(self):
        self.assertEqual(send_pacing.count_words("Hello, world! It's 2026."), 4)

    def test_exactly_20_words_does_not_wait(self):
        text = " ".join(["word"] * 20)
        self.assertFalse(send_pacing.is_long_message(text))

    def test_21_words_waits_for_ai(self):
        text = " ".join(["word"] * 21)
        self.assertTrue(send_pacing.is_long_message(text))

        async def run():
            with mock.patch.object(send_pacing.asyncio, "sleep", new=mock.AsyncMock()) as sl:
                waited = await send_pacing.wait_before_send(text, "ai")
            return waited, sl.await_args

        waited, call = asyncio.run(run())
        self.assertTrue(waited)
        self.assertEqual(call.args[0], 20.0)

    def test_human_long_message_does_not_wait(self):
        text = " ".join(["word"] * 30)

        async def run():
            with mock.patch.object(send_pacing.asyncio, "sleep", new=mock.AsyncMock()) as sl:
                waited = await send_pacing.wait_before_send(text, "human")
            return waited, sl.await_count

        waited, n = asyncio.run(run())
        self.assertFalse(waited)
        self.assertEqual(n, 0)

    def test_unified_send_calls_pacing_before_provider(self):
        with open(os.path.join(_SERVICE, "services", "unified_send_service.py"),
                  encoding="utf-8") as f:
            src = f.read()
        self.assertIn("wait_before_send(part, _sender_type)", src,
                      "统一发送路径必须在真正调 Provider 前检查长消息")


if __name__ == "__main__":
    unittest.main()
