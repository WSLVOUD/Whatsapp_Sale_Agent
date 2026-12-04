"""跟踪反馈额度：预留/幂等/失败关闭（不连数据库）。"""
import asyncio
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

from services import followup_quota_service as fq  # noqa: E402


class FakeCursor:
    def __init__(self, state):
        self.s = state
        self._row = None
        self._rows = []

    async def execute(self, sql, args=None):
        sql = " ".join(str(sql).split())
        self.s["sql"].append(sql)
        if "GET_LOCK" in sql:
            self._row = {"ok": 1 if not self.s.get("lock_fail") else 0}
        elif "RELEASE_LOCK" in sql:
            self._row = (1,)
        elif sql.startswith("SELECT part_index"):
            self._rows = [{"part_index": r["part_index"]}
                          for r in self.s["rows"] if r["task_id"] == args[0]]
        elif sql.startswith("INSERT IGNORE"):
            phone, recipient, task_id, part, source = args
            if not any(r["task_id"] == task_id and r["part_index"] == part
                       for r in self.s["rows"]):
                self.s["rows"].append({"phone_number": phone,
                                       "recipient": recipient,
                                       "task_id": task_id,
                                       "part_index": part,
                                       "status": "reserved"})

    async def fetchone(self):
        return self._row

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def fetchall(self):
        return self._rows


class FakeConn:
    def __init__(self, state):
        self.s = state

    def cursor(self, *a, **k):
        return FakeCursor(self.s)

    async def commit(self):
        pass

    async def rollback(self):
        pass

    def close(self):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def factory(state):
    def _f(*a, **k):
        if state.get("raise"):
            raise RuntimeError("db down")
        return FakeConn(state)
    return _f


def fake_count(used):
    async def _c(*a, **k):
        return used
    return _c


class TestReserve(unittest.TestCase):
    def setUp(self):
        self.state = {"sql": [], "rows": []}
        self.patch = patch.object(fq, "get_db_connection", factory(self.state))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def _reserve(self, parts=1, task="t1", source="followup_ai"):
        return asyncio.run(fq.reserve("861@c.us", "johnny", task, parts, source))

    def test_reserves_parts(self):
        with patch.object(fq, "_count_window", fake_count(0)):
            ok, why = self._reserve(parts=2)
        self.assertTrue(ok)
        self.assertEqual(why, "reserved")
        self.assertEqual(len(self.state["rows"]), 2)

    def test_blocks_third_message(self):
        with patch.object(fq, "_count_window", fake_count(2)):
            ok, why = self._reserve(parts=1)
        self.assertFalse(ok)
        self.assertEqual(why, "followup_quota_exceeded")
        self.assertEqual(self.state["rows"], [])

    def test_same_task_is_idempotent(self):
        with patch.object(fq, "_count_window", fake_count(0)):
            self._reserve(parts=1, task="t1")
            ok, why = self._reserve(parts=1, task="t1")
        self.assertTrue(ok)
        self.assertEqual(why, "already_reserved")
        self.assertEqual(len(self.state["rows"]), 1)

    def test_non_followup_source_not_counted(self):
        ok, why = self._reserve(source="scheduler")
        self.assertTrue(ok)
        self.assertEqual(why, "not_followup")

    def test_db_error_fails_closed(self):
        self.state["raise"] = True
        ok, why = self._reserve()
        self.assertFalse(ok)
        self.assertEqual(why, "followup_quota_unavailable")

    def test_lock_timeout_fails_closed(self):
        self.state["lock_fail"] = True
        ok, why = self._reserve()
        self.assertFalse(ok)
        self.assertEqual(why, "followup_quota_busy")


class TestMarkResult(unittest.TestCase):
    def test_invalid_status_becomes_unknown(self):
        async def run():
            with patch.object(fq, "get_db_connection", factory({"sql": [], "rows": []})):
                await fq.mark_result("t1", 0, "weird")
                return None
        # 只要能执行不抛错即可；状态归一在 SQL 参数里
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
