"""Phase 15 · Provider HTTP 4xx/5xx 状态矩阵（纯离线）。

对 400/401/403/404/429/500/502/503 逐一验证：
  1. `wa_send.classify_http` 的分类；
  2. 该分类经 `outbox_worker._finish` 写回后的 outbox 状态：
     failed / retry_wait（retryable）/ unknown。

额外用 302 覆盖 `unknown` 分支：结果不确定时绝不能自动重发。
"""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql import outbox                        # noqa: E402
from dbmysql import outbox_worker as worker      # noqa: E402
from services import outbox_service               # noqa: E402
import wa_send                                    # noqa: E402
from wa_send import classify_http                 # noqa: E402

from . import fakes                               # noqa: E402

CHAT = "8613@c.us"
RECIPIENT = "ethan.dai"
INSTANCE = "instance163251"

# code -> (classify_http outcome, outbox status after one worker pass)
HTTP_MATRIX = (
    (400, "failed", outbox.STATUS_FAILED),
    (401, "failed", outbox.STATUS_FAILED),
    (403, "failed", outbox.STATUS_FAILED),
    (404, "failed", outbox.STATUS_FAILED),
    (429, "retryable", outbox.STATUS_RETRY_WAIT),
    (500, "retryable", outbox.STATUS_RETRY_WAIT),
    (502, "retryable", outbox.STATUS_RETRY_WAIT),
    (503, "retryable", outbox.STATUS_RETRY_WAIT),
)
UNKNOWN_CODES = (302, 0)


class FakeResponse:
    def __init__(self, status_code, text):
        self.status_code = status_code
        self.text = text


class TestClassifyHttpMatrix(unittest.TestCase):
    def test_classify_http_matrix(self):
        for code, expected, _ in HTTP_MATRIX:
            with self.subTest(code=code):
                outcome, provider_id, error = classify_http(
                    code, f"<html>{code} error</html>")
                self.assertEqual(outcome, expected, f"HTTP {code} 分类错误")
                self.assertEqual(provider_id, "")
                self.assertIn(str(code), error)

    def test_unknown_status_codes_are_unknown(self):
        for code in UNKNOWN_CODES:
            with self.subTest(code=code):
                self.assertEqual(classify_http(code, "<html>x</html>")[0], "unknown")


class ProviderMatrixBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self._patcher = fakes.patch_outbox(self.db)   # provider=None → 真实 wa_send
        self._patcher.__enter__()
        self.calls = []

    def tearDown(self):
        self._patcher.__exit__(None, None, None)

    def _provider(self, status_code, body="<html>error</html>"):
        def fake_post(*args, **kwargs):
            self.calls.append((status_code, args, kwargs))
            return FakeResponse(status_code, body)
        return fake_post

    async def _enqueue(self, action):
        return await outbox_service.begin(
            "unified_text", INSTANCE, RECIPIENT, CHAT, "text",
            {"text": "hello", "source": "crm_manual"},
            business_action_id=action, dispatch="worker")

    async def _process(self, status_code, action):
        prep = await self._enqueue(action)
        with patch.object(wa_send.requests, "post", self._provider(status_code)):
            await worker.process_once()
        return prep


class TestOutboxStatusMatrix(ProviderMatrixBase):
    async def test_each_http_status_routes_to_expected_outbox_status(self):
        for code, _outcome, expected_status in HTTP_MATRIX:
            with self.subTest(code=code):
                prep = await self._process(code, f"matrix-{code}")
                row = self.db.outbox[prep["oid"]]
                self.assertEqual(row["status"], expected_status,
                                 f"HTTP {code} 应路由到 {expected_status}")
                self.assertIn(f"HTTP {code}", row["last_error"] or "")
                if expected_status == outbox.STATUS_FAILED:
                    self.assertEqual(row["provider_status"], "failed")
                    self.assertIsNone(row["next_attempt_at"])
                else:
                    self.assertEqual(row["resolution_reason"], "provider_retryable")
                    self.assertIsNotNone(row["next_attempt_at"])
                    self.assertGreater(row["next_attempt_at"], datetime.now())
        self.assertEqual(len(self.calls), len(HTTP_MATRIX),
                         "每个状态码只应发一次 HTTP 请求")

    async def test_retryable_status_is_picked_again_after_backoff(self):
        prep = await self._process(503, "matrix-503-retry")
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_RETRY_WAIT)
        # 退避未到点：worker 不能领取
        self.assertFalse(await worker.process_once())
        # 退避到点：允许再试，attempts 递增
        row["next_attempt_at"] = datetime.now() - timedelta(seconds=1)
        with patch.object(wa_send.requests, "post", self._provider(200, '{"sent":"true","id":"p1"}')):
            self.assertTrue(await worker.process_once())
        self.assertEqual(row["status"], outbox.STATUS_ACCEPTED)
        self.assertEqual(row["provider_msg_id"], "p1")

    async def test_same_code_never_auto_retries_unknown(self):
        for code in UNKNOWN_CODES:
            with self.subTest(code=code):
                prep = await self._process(code, f"matrix-unknown-{code}")
                row = self.db.outbox[prep["oid"]]
                self.assertEqual(row["status"], outbox.STATUS_UNKNOWN)
                self.assertEqual(row["resolution_reason"], "provider_ambiguous")
                row["next_attempt_at"] = datetime.now() - timedelta(seconds=1)
                self.assertFalse(await worker.process_once(),
                                 f"HTTP {code} 结果不确定时不能自动重发")
        self.assertEqual(len(self.calls), len(UNKNOWN_CODES))


if __name__ == "__main__":
    unittest.main(verbosity=2)
