"""跟踪反馈计划：额度满时「改到下次有额度的时间」的回归测试。

覆盖：
  · 绝对时间顺延 `reschedule_step(step_id, send_at)`（额度用尽时用）；
  · 发送失败重试 `reschedule_step_retry(step_id, tries, delay)`（+10/+30 分钟）；
  · 两个函数名字不能再互相覆盖（历史上重名导致额度顺延 TypeError 被吞）。
"""
import asyncio
import inspect
import os
import sys
import unittest
from datetime import datetime
from unittest import mock
from unittest.mock import AsyncMock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql.repositories import followup_plan_repository as repo  # noqa: E402
from services import followup_plan_service as fp  # noqa: E402


class _FakeCursor:
    def __init__(self):
        self.executed = []
        self.rowcount = 0

    async def execute(self, sql, params=None):
        self.executed.append((sql, params))
        self.rowcount = 1

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _FakeConn:
    def __init__(self, cur):
        self._cur = cur

    def cursor(self):
        return self._cur

    def close(self):
        pass


class TestRescheduleStep(unittest.TestCase):
    def test_absolute_time_update(self):
        """额度满：把 send_at 改成「下次有额度」的绝对时间，保持 pending。"""
        cur = _FakeCursor()
        conn = _FakeConn(cur)
        when = datetime(2026, 12, 2, 10, 30)

        with mock.patch.object(repo, "_db", AsyncMock(return_value=conn)):
            ok = asyncio.run(fp.reschedule_step(11, when))

        self.assertTrue(ok)
        sql, params = cur.executed[-1]
        self.assertIn("SET send_at=%s", sql)
        self.assertIn("status IN ('pending','sending')", sql)
        self.assertEqual(params, (when, 11))

    def test_accepts_two_args(self):
        params = list(inspect.signature(fp.reschedule_step).parameters)
        self.assertEqual(params, ["step_id", "send_at"],
                         "额度顺延必须收绝对时间，不能再被 3 参数重试函数覆盖")

    def test_retry_function_kept_separate(self):
        params = list(inspect.signature(fp.reschedule_step_retry).parameters)
        self.assertEqual(params, ["step_id", "tries", "delay"])

    def test_mark_step_failed_uses_retry(self):
        with mock.patch.object(fp, "sending_step_retry",
                               AsyncMock(return_value={"retry_count": 0})), \
             mock.patch.object(fp, "reschedule_step_retry", AsyncMock()) as retry:
            asyncio.run(fp.mark_step_failed(5))
        retry.assert_awaited_once_with(5, 1, 10)


if __name__ == "__main__":
    unittest.main()
