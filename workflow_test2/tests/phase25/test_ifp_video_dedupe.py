"""IFP 视频去重回归测试。

真实故障：客户 11-15 收过视频，ifp_video_log 留下 sent_at=11-15；
旧 mark_sent 用 INSERT IGNORE，11-27 再发时时间没有前进，
already_sent() 认为「旧行 < 本次开场白」→ 放行，n8n 触发和 Agent 兜底
两个入口各发一次，客户收到两条视频。
"""
from __future__ import annotations

import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql.repositories import ifp_video_repository as repo  # noqa: E402
from services import ifp_video_service as svc  # noqa: E402

PHONE = "8618040853527@c.us"


class _Cursor:
    def __init__(self, conn):
        self.conn = conn
        self.row = None
        self.rowcount = 0
        self.sql = ""
        self.args = ()

    async def execute(self, sql, args=()):
        self.sql = " ".join(str(sql).split())
        self.args = args
        if "MAX(message_time)" in self.sql:
            self.row = {"t": self.conn.greeting}
        elif "MAX(time)" in self.sql:
            self.row = {"t": self.conn.greeting}
        elif "SELECT sent_at" in self.sql:
            self.row = {"sent_at": self.conn.sent_at}
        elif "SELECT time FROM conversations" in self.sql:
            self.row = ({"time": self.conn.chat_time}
                        if self.conn.chat_time else None)
        else:
            self.row = None

    async def fetchone(self):
        return self.row

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _Conn:
    def __init__(self, *, greeting=None, sent_at=None, chat_time=None):
        self.greeting = greeting
        self.sent_at = sent_at
        self.chat_time = chat_time
        self.closed = False

    def cursor(self, *args, **kwargs):
        return _Cursor(self)

    def close(self):
        self.closed = True


class TestAlreadySentUsesCurrentRound(unittest.TestCase):
    def _run(self, conn):
        async def fake_db():
            return conn
        with patch.object(svc, "_db", new=fake_db):
            import asyncio
            return asyncio.run(svc.already_sent(PHONE))

    def test_stale_log_row_does_not_hide_current_round_video(self):
        """旧日志行 + 本轮还没发 → False（允许本轮发送）。"""
        now = datetime.now()
        conn = _Conn(greeting=now, sent_at=now - timedelta(days=10))
        self.assertFalse(self._run(conn))

    def test_stale_log_row_plus_chat_text_means_current_round_sent(self):
        """旧日志行，但本轮聊天里已有视频说明 → True（不再重发）。"""
        now = datetime.now()
        conn = _Conn(greeting=now - timedelta(minutes=1),
                     sent_at=now - timedelta(days=10), chat_time=now)
        self.assertTrue(self._run(conn))

    def test_fresh_log_row_means_current_round_sent(self):
        now = datetime.now()
        conn = _Conn(greeting=now - timedelta(minutes=1), sent_at=now)
        self.assertTrue(self._run(conn))

    def test_no_greeting_is_conservative(self):
        conn = _Conn(greeting=None, sent_at=datetime.now())
        self.assertTrue(self._run(conn))


class _RepoCursor:
    def __init__(self, rowcount):
        self.rowcount = rowcount
        self.sql = ""
        self.args = ()

    async def execute(self, sql, args=()):
        self.sql = " ".join(str(sql).split())
        self.args = args


class TestClaimAndMarkSql(unittest.IsolatedAsyncioTestCase):
    async def test_claim_is_atomic_upsert(self):
        cur = _RepoCursor(rowcount=2)
        ok = await repo.claim_send(cur, PHONE, datetime.now())
        self.assertTrue(ok)
        self.assertIn("ON DUPLICATE KEY UPDATE", cur.sql)
        self.assertIn("IF(sent_at >= %s, sent_at, NOW())", cur.sql)

    async def test_claim_losing_race_returns_false(self):
        cur = _RepoCursor(rowcount=0)
        self.assertFalse(await repo.claim_send(cur, PHONE, datetime.now()))

    async def test_mark_sent_advances_timestamp(self):
        cur = _RepoCursor(rowcount=2)
        await repo.mark_sent(cur, PHONE)
        self.assertIn("ON DUPLICATE KEY UPDATE sent_at=NOW()", cur.sql)


if __name__ == "__main__":
    unittest.main()
