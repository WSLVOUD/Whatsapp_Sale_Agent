"""额度释放时间：必须是「最早发送时间 + 窗口长度 + 余量」，不能是发送时间本身。"""
import asyncio
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import followup_quota_service as fq  # noqa: E402


class _Cur:
    def __init__(self, row):
        self.row = row
        self.executed = []

    async def execute(self, sql, params=None):
        self.executed.append((sql, params))

    async def fetchone(self):
        return self.row

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _Conn:
    def __init__(self, cur):
        self._cur = cur

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def cursor(self):
        return self._cur


class TestEarliestExpiry(unittest.TestCase):
    def test_adds_window_and_margin(self):
        sent_at = datetime(2026, 11, 29, 10, 0)
        cur = _Cur((sent_at,))
        with mock.patch.object(fq, "get_db_connection", lambda: _Conn(cur)):
            out = asyncio.run(fq.earliest_expiry("861@c.us", "ethan.dai"))

        self.assertEqual(out, sent_at + timedelta(hours=fq.WINDOW_HOURS, minutes=1))
        sql, params = cur.executed[-1]
        self.assertIn("MIN(COALESCE(sent_at, reserved_at))", sql)
        self.assertEqual(params[-1], fq.WINDOW_HOURS,
                         "最后一个参数是窗口小时数")

    def test_none_when_no_rows(self):
        cur = _Cur((None,))
        with mock.patch.object(fq, "get_db_connection", lambda: _Conn(cur)):
            self.assertIsNone(asyncio.run(fq.earliest_expiry("861@c.us", "ethan.dai")))


class TestRemaining(unittest.TestCase):
    def test_subtracts_used_from_max(self):
        cur = _Cur((2,))
        with mock.patch.object(fq, "get_db_connection", lambda: _Conn(cur)):
            left = asyncio.run(fq.remaining("861@c.us", "ethan.dai"))
        self.assertEqual(left, max(0, fq.MAX_PER_WINDOW - 2))

    def test_zero_when_over(self):
        cur = _Cur((9,))
        with mock.patch.object(fq, "get_db_connection", lambda: _Conn(cur)):
            self.assertEqual(
                asyncio.run(fq.remaining("861@c.us", "ethan.dai")), 0)


if __name__ == "__main__":
    unittest.main()
