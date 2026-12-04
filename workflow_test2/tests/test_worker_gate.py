"""outbox worker 发送前的 AI 闸门：入队后被人工接管也不能再发。"""
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

os.environ.setdefault("AUTH_SECRET_KEY", "test-secret")
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from dbmysql import caozuo, outbox_worker as worker  # noqa: E402
import asyncio                                        # noqa: E402


class TestWorkerGate(unittest.TestCase):
    def test_takeover_blocks_queued_send(self):
        finished = []

        async def fake_claim():
            return {"id": 7, "message_type": "text", "recipient": "johnny",
                    "chat_id": "861@c.us",
                    "payload": '{"text":"hello","source":"agent"}'}

        async def fake_finish(row, outcome, provider_id="", error=""):
            finished.append((outcome, error))

        async def fake_gate(chat_id, recipient, source):
            return "takeover"

        with patch.object(worker, "_claim", fake_claim), \
                patch.object(worker, "_finish", fake_finish), \
                patch.object(worker, "_gate_deny", fake_gate):
            worked = asyncio.run(worker.process_once())

        self.assertTrue(worked)
        self.assertEqual(len(finished), 1)
        self.assertEqual(finished[0][0], "failed")
        self.assertIn("ai_gate_denied:takeover", finished[0][1])

    def test_human_source_bypasses_gate(self):
        async def fake_state(chat_id, recipient):
            raise AssertionError("人工发送不应查 AI 状态")

        async def fake_taken(chat_id, recipient):
            raise AssertionError("人工发送不应查接管")

        with patch.object(caozuo, "get_ai_state", fake_state), \
                patch.object(caozuo, "is_taken_over", fake_taken):
            deny = asyncio.run(worker._gate_deny(
                "861@c.us", "johnny", "media_file_b64"))
        self.assertEqual(deny, "")

    def test_ai_state_off_blocks(self):
        async def fake_state(chat_id, recipient):
            return 0

        async def fake_taken(chat_id, recipient):
            return False

        with patch.object(caozuo, "get_ai_state", fake_state), \
                patch.object(caozuo, "is_taken_over", fake_taken):
            deny = asyncio.run(worker._gate_deny(
                "861@c.us", "johnny", "agent"))
        self.assertEqual(deny, "ai_state_off")

    def test_gate_error_fails_closed(self):
        """Phase 4 · Task 4.13：数据库异常不能当成“允许发送”。"""
        async def boom(*a, **k):
            raise RuntimeError("db down")

        with patch.object(caozuo, "get_ai_state", boom):
            deny = asyncio.run(worker._gate_deny(
                "861@c.us", "johnny", "agent"))
        self.assertEqual(deny, "gate_error")

    def test_gate_error_legacy_fail_open_when_disabled(self):
        """OUTBOX_GATE_STRICT=0 时保留旧的放行行为（可回滚）。"""
        async def boom(*a, **k):
            raise RuntimeError("db down")

        with patch.object(caozuo, "get_ai_state", boom), \
                patch.object(worker, "GATE_STRICT", False):
            deny = asyncio.run(worker._gate_deny(
                "861@c.us", "johnny", "agent"))
        self.assertEqual(deny, "")

    def test_missing_recipient_fails_closed(self):
        """Phase 4：归属缺失无法证明允许，默认不发送。"""
        async def boom(*a, **k):
            raise AssertionError("归属缺失时不应查状态")

        with patch.object(caozuo, "get_ai_state", boom):
            self.assertEqual(asyncio.run(worker._gate_deny("861@c.us", "", "agent")),
                             "no_identity")
            self.assertEqual(asyncio.run(worker._gate_deny("", "johnny", "agent")),
                             "no_identity")

    def test_missing_recipient_legacy_fail_open_when_disabled(self):
        async def boom(*a, **k):
            raise AssertionError("归属缺失时不应查状态")

        with patch.object(caozuo, "get_ai_state", boom), \
                patch.object(worker, "GATE_STRICT", False):
            self.assertEqual(asyncio.run(worker._gate_deny("861@c.us", "", "agent")), "")
            self.assertEqual(asyncio.run(worker._gate_deny("", "johnny", "agent")), "")


if __name__ == "__main__":
    unittest.main()
