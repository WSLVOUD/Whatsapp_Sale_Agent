"""Phase 35 · 画像每 3 条客户消息自动重判。"""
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

from agents_tools import skill_customer  # noqa: E402


class _Cur:
    def __init__(self, count):
        self.count = count

    async def execute(self, sql, params):
        self.sql = sql
        self.params = params

    async def fetchone(self):
        return {"c": self.count}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Conn:
    def __init__(self, count):
        self.cur = _Cur(count)

    def cursor(self, *a, **kw):
        return self.cur

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def _profile(count, manual=0):
    return {
        "profile_type": "considering",
        "msg_count": count,
        "manual": manual,
        "updated_at": datetime.now() - timedelta(minutes=5),
    }


class TestProfileRefreshEveryThreeMessages(unittest.TestCase):
    def _run(self, now_count, saved_count, manual=0):
        conn = _Conn(now_count)

        async def fake_profile(phone):
            return _profile(saved_count, manual)

        with mock.patch.object(skill_customer, "get_profile", fake_profile), \
                mock.patch.object(skill_customer, "get_db_connection", lambda: conn):
            return asyncio.run(skill_customer.need_refresh("8613@c.us"))

    def test_two_new_messages_do_not_refresh(self):
        self.assertFalse(self._run(now_count=7, saved_count=5))

    def test_three_new_messages_refresh(self):
        self.assertTrue(self._run(now_count=8, saved_count=5))

    def test_no_new_message_does_not_refresh(self):
        self.assertFalse(self._run(now_count=5, saved_count=5))

    def test_manual_profile_never_refreshes(self):
        self.assertFalse(self._run(now_count=99, saved_count=5, manual=1))


if __name__ == "__main__":
    unittest.main()
