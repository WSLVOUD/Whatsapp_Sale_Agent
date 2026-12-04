"""Phase 35 · 客户表情（reaction）落库与推送。"""
import asyncio
import os
import sys
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import reaction_ingest  # noqa: E402


class _Cur:
    def __init__(self, row):
        self.row = row
        self.updates = []

    async def execute(self, sql, params):
        if sql.startswith("UPDATE"):
            self.updates.append((sql, params))

    async def fetchone(self):
        return self.row

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Conn:
    def __init__(self, row):
        self.cur = _Cur(row)

    def cursor(self, *a, **kw):
        return self.cur

    async def commit(self):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def _payload(emoji="👍", from_me=False):
    return {
        "event_type": "message_reaction",
        "instance": "180338",
        "data": {
            "id": "true_target_1",
            "body": emoji,
            "from": "22575750369@c.us",
            "to": "8619926823160@c.us",
            "fromMe": from_me,
        },
    }


def _wrapped_payload(emoji="👍", from_me=False):
    """n8n 真实投递形状：webhook item 外面还有一层 {headers, params, query, body}。"""
    return {
        "headers": {"content-type": "application/json"},
        "params": {},
        "query": {},
        "body": _payload(emoji, from_me),
    }


class TestReactionIngest(unittest.TestCase):
    def _run(self, emoji="👍"):
        conn = _Conn({
            "id": 63875, "phone_number": "22575750369@c.us",
            "recipient": "johnny", "role": "Johnny", "chat": "hello",
        })

        async def fake_notify(*a, **k):
            return None

        with mock.patch.object(reaction_ingest, "get_db_connection", lambda: conn), \
                mock.patch.object(reaction_ingest, "_notify_6003", fake_notify):
            out = asyncio.run(reaction_ingest.handle_reaction(_payload(emoji)))
        return out, conn.cur.updates

    def test_sets_reaction_on_target_message(self):
        out, updates = self._run("👍")
        self.assertTrue(out["handled"])
        self.assertEqual(out["target_msgid"], "true_target_1")
        self.assertEqual(updates[0][1], ("👍", 63875))

    def test_empty_reaction_does_not_clear_existing(self):
        out, updates = self._run("")
        self.assertFalse(out["handled"])
        self.assertEqual(updates, [])

    def test_own_reaction_is_also_rendered(self):
        conn = _Conn({
            "id": 1, "phone_number": "22575750369@c.us",
            "recipient": "johnny", "role": "Johnny", "chat": "hello",
        })
        with mock.patch.object(reaction_ingest, "get_db_connection", lambda: conn), \
                mock.patch.object(reaction_ingest, "_notify_6003", mock.AsyncMock()):
            out = asyncio.run(reaction_ingest.handle_reaction(_payload(from_me=True)))
        self.assertTrue(out["handled"])
        self.assertEqual(conn.cur.updates[0][1], ("👍", 1))

    def test_n8n_wrapped_payload_keeps_emoji(self):
        """n8n 投递的是 {headers, params, query, body:{event_type, data:{body:emoji}}}。

        旧实现只看 payload['data']，于是 emoji / from 全空，表情被当成“取消”丢掉 ——
        这是生产上“客户点了表情但平台不显示”的真正原因。
        """
        conn = _Conn({
            "id": 64213, "phone_number": "8618040853527@c.us",
            "recipient": "sam", "role": "Sam", "chat": "ok",
        })

        async def fake_notify(*a, **k):
            return None

        with mock.patch.object(reaction_ingest, "get_db_connection", lambda: conn), \
                mock.patch.object(reaction_ingest, "_notify_6003", fake_notify):
            out = asyncio.run(reaction_ingest.handle_reaction(_wrapped_payload("👍")))

        self.assertTrue(out["handled"], "真实 n8n 形状的 payload 不能被当成空 reaction")
        self.assertEqual(out["target_msgid"], "true_target_1")
        self.assertEqual(conn.cur.updates[0][1], ("👍", 64213))


if __name__ == "__main__":
    unittest.main()
