"""握手表情（AI 开关暗号）回归测试。

线上问题（2026-12-01 日志可查）：
  · `/client/emoji` 旧实现是「消息里**包含** 🤝 就暂停」的子串匹配，
    于是「Any questions or thoughts, feel free to let me know🤝」这种正常句子
    把 AI 停掉了；
  · 同一条消息在 6001 存消息入口（`_handle_handshake_state`）用的是整条等值匹配，
    两处判法不同 → 「🤝🤝🤝」「🤝️🤝」这类写法时灵时不灵；
  · 存消息入口恢复 AI 时没有解除人工接管，会出现「界面已接入、AI 不回复」。

现在两个入口共用 `common_func.ai_switch_emoji.classify`。
"""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

os.environ.setdefault("WHATSAPP_MAIL_SENDER_EMAIL", "test@example.com")
os.environ.setdefault("WHATSAPP_MAIL_SENDER_PASSWORD", "test-only")

from common_func import ai_switch_emoji as sw   # noqa: E402
import api.dbchat as dbchat                     # noqa: E402
import api.client as client                     # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


class FakeCursor:
    def __init__(self):
        self.rowcount = 0

    async def execute(self, sql, args=None):
        self.rowcount = 1

    async def fetchone(self):
        return None

    async def fetchall(self):
        return []


class FakeCursorCtx:
    def __init__(self, cur):
        self.cur = cur

    async def __aenter__(self):
        return self.cur

    async def __aexit__(self, *a):
        return False


class FakeConn:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def cursor(self, *a, **k):
        return FakeCursorCtx(FakeCursor())

    async def commit(self):
        return None


def fake_conn(*a, **k):
    return FakeConn()


class TestClassify(unittest.TestCase):
    def test_single_handshake_pauses(self):
        self.assertEqual(sw.classify("🤝"), "pause")

    def test_double_handshake_resumes(self):
        self.assertEqual(sw.classify("🤝🤝"), "resume")

    def test_three_handshakes_still_resume(self):
        self.assertEqual(sw.classify("🤝🤝🤝"), "resume")

    def test_variation_selector_between_emoji(self):
        self.assertEqual(sw.classify("🤝\ufe0f🤝"), "resume")

    def test_zwj_between_emoji(self):
        self.assertEqual(sw.classify("🤝\u200d🤝"), "resume")

    def test_sentence_with_trailing_handshake_is_not_a_signal(self):
        self.assertIsNone(
            sw.classify("Any questions or thoughts, feel free to let me know🤝"))

    def test_text_with_handshake_and_other_emoji_is_not_a_signal(self):
        self.assertIsNone(sw.classify("🤝🙂"))

    def test_empty_is_not_a_signal(self):
        self.assertIsNone(sw.classify("  "))


class TestEmojiEndpoint(unittest.TestCase):
    def _run(self, text):
        calls = []

        async def fake_set(phone, enabled, recipient=None):
            calls.append(("set", phone, enabled, recipient))
            return True

        async def fake_clear(phone, rec):
            calls.append(("clear", phone, rec))
            return True

        async def fake_save(phone, text, recipient):
            return None

        async def fake_notify(*a, **k):
            return None

        with patch.object(client, "set_ai_state", fake_set), \
             patch.object(client, "_clear_takeover", fake_clear), \
             patch.object(client, "_save_emoji_message", fake_save), \
             patch.object(client, "_notify_6003_ai_state", fake_notify):
            r = asyncio.run(client.emoji_switch(
                ChatID="861@c.us", recipient="johnny", text=text))
        return r, calls

    def test_sentence_with_handshake_is_ignored(self):
        r, calls = self._run("Any questions or thoughts, feel free to let me know🤝")
        self.assertEqual(r["state"], "ignored")
        self.assertEqual(calls, [], "夹带文字的句子不能改 AI 开关")

    def test_single_handshake_pauses(self):
        r, calls = self._run("🤝")
        self.assertEqual(r["action"], "pause")
        self.assertEqual(calls, [("set", "861@c.us", 0, "johnny")])

    def test_double_handshake_resumes_and_clears_takeover(self):
        r, calls = self._run("🤝🤝")
        self.assertEqual(r["action"], "resume")
        self.assertIn(("set", "861@c.us", 1, "johnny"), calls)
        self.assertIn(("clear", "861@c.us", "johnny"), calls)


class TestStorageEntry(unittest.TestCase):
    def _run(self, origin, chat):
        calls = []

        async def fake_set(phone, enabled, recipient=None):
            calls.append(("set", enabled))
            return True

        async def fake_clear(phone, rec):
            calls.append(("clear", phone, rec))
            return True

        with patch.object(dbchat, "get_db_connection", fake_conn), \
             patch("common_func.client_data.set_ai_state", fake_set), \
             patch("common_func.takeover.clear_takeover", fake_clear):
            asyncio.run(dbchat._handle_handshake_state(
                "861@c.us", "johnny", chat, origin))
        return calls

    def test_sentence_with_handshake_does_not_touch_switch(self):
        self.assertEqual(
            self._run("human", "Any questions or thoughts🤝"), [])

    def test_double_handshake_resumes_and_clears_takeover(self):
        calls = self._run("human", "🤝🤝")
        self.assertIn(("set", 1), calls)
        self.assertIn(("clear", "861@c.us", "johnny"), calls)

    def test_customer_message_cannot_toggle(self):
        self.assertEqual(self._run("customer", "🤝🤝"), [])


if __name__ == "__main__":
    unittest.main()
