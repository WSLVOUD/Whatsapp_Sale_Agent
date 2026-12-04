"""Phase 1/5 可靠性逻辑测试（不连数据库、不发网络请求）。

覆盖计划第 5 章中可离线验证的部分：
  * 稳定幂等键：同动作同 key、不同动作不同 key
  * Provider 结果分类：accepted / unknown / retryable / failed
  * 租约过期后的状态路由：unknown 绝不自动重发
  * 重试退避与 attempts 上限
"""
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql import outbox                      # noqa: E402
import dbmysql.outbox_worker as worker          # noqa: E402
from wa_send import classify_http               # noqa: E402


class TestStableIdempotencyKey(unittest.TestCase):
    def test_same_business_action_same_key(self):
        a = outbox.stable_key("run-123", "instance163251", "ethan.dai", "8613@c.us", "text", 0)
        b = outbox.stable_key("run-123", "instance163251", "ethan.dai", "8613@c.us", "text", 0)
        self.assertEqual(a, b, "同一业务动作必须生成同一个幂等键")

    def test_different_business_action_different_key(self):
        a = outbox.stable_key("run-123", "i", "r", "c", "text", 0)
        b = outbox.stable_key("run-124", "i", "r", "c", "text", 0)
        self.assertNotEqual(a, b, "正文相同但业务动作不同的消息必须能分别入队")

    def test_part_index_separates_split_messages(self):
        a = outbox.stable_key("run-123", "i", "r", "c", "text", 0)
        b = outbox.stable_key("run-123", "i", "r", "c", "text", 1)
        self.assertNotEqual(a, b)

    def test_scope_is_part_of_key(self):
        base = outbox.stable_key("run-123", "i1", "r", "c", "text", 0)
        self.assertNotEqual(base, outbox.stable_key("run-123", "i2", "r", "c", "text", 0))
        self.assertNotEqual(base, outbox.stable_key("run-123", "i1", "r2", "c", "text", 0))
        self.assertNotEqual(base, outbox.stable_key("run-123", "i1", "r", "c2", "text", 0))

    def test_legacy_key_is_unique(self):
        a = outbox.legacy_key("i", "r", "c", "text")
        b = outbox.legacy_key("i", "r", "c", "text")
        self.assertNotEqual(a, b, "无业务动作 ID 时必须保留随机性，避免误吞合法消息")

    def test_key_is_sha256_hex(self):
        k = outbox.stable_key("x", "i", "r", "c", "text", 0)
        self.assertEqual(len(k), 64)
        int(k, 16)  # 必须是合法十六进制


class TestProviderClassification(unittest.TestCase):
    def test_accepted_with_id(self):
        outcome, pid, err = classify_http(200, '{"sent":"true","id":"2273"}')
        self.assertEqual(outcome, "accepted")
        self.assertEqual(pid, "2273")
        self.assertEqual(err, "")

    def test_200_without_id_is_unknown_not_accepted(self):
        outcome, pid, _ = classify_http(200, '{"sent":"true"}')
        self.assertEqual(outcome, "unknown")
        self.assertEqual(pid, "")

    def test_sent_false_is_failed(self):
        outcome, _, err = classify_http(200, '{"sent":"false","message":"bad number"}')
        self.assertEqual(outcome, "failed")
        self.assertIn("sent_false", err)

    def test_non_json_200_is_unknown(self):
        outcome, _, _ = classify_http(200, "<html>gateway</html>")
        self.assertEqual(outcome, "unknown")

    def test_rate_limit_is_retryable(self):
        self.assertEqual(classify_http(429, "too many")[0], "retryable")
        self.assertEqual(classify_http(503, "down")[0], "retryable")

    def test_bad_request_is_failed_not_retryable(self):
        self.assertEqual(classify_http(400, "bad")[0], "failed")
        self.assertEqual(classify_http(401, "unauthorized")[0], "failed")

    def test_redirect_is_unknown(self):
        self.assertEqual(classify_http(302, "")[0], "unknown")


class TestFinishRouting(unittest.IsolatedAsyncioTestCase):
    async def _run_finish(self, outcome, attempts=0, error="boom"):
        calls = []

        async def fake_mark(oid, status, provider_msg_id="", error="", **kw):
            calls.append(("mark", status, provider_msg_id, kw))
            return True

        async def fake_retry(oid, delay, error="", **kw):
            calls.append(("retry_wait", delay, error, kw))
            return True

        row = {"id": 7, "claim_version": 3, "attempts": attempts}
        with patch.object(outbox, "mark", fake_mark), \
             patch.object(outbox, "mark_retry_wait", fake_retry):
            await worker._finish(row, outcome, "pid-1", error)
        return calls

    async def test_accepted_marks_accepted(self):
        calls = await self._run_finish("accepted")
        self.assertEqual(calls[0][1], outbox.STATUS_ACCEPTED)
        self.assertEqual(calls[0][3]["provider_status"], "accepted")

    async def test_unknown_never_retries(self):
        calls = await self._run_finish("unknown")
        kinds = [c[0] for c in calls]
        self.assertIn("mark", kinds)
        self.assertNotIn("retry_wait", kinds, "UNKNOWN 绝不能自动重试")
        self.assertEqual(calls[0][1], outbox.STATUS_UNKNOWN)
        self.assertEqual(calls[0][3]["resolution_reason"], "provider_ambiguous")

    async def test_retryable_goes_to_retry_wait(self):
        calls = await self._run_finish("retryable", attempts=0)
        self.assertEqual(calls[0][0], "retry_wait")
        self.assertGreater(calls[0][1], 0)

    async def test_retryable_exhausted_becomes_failed(self):
        calls = await self._run_finish("retryable", attempts=worker.MAX_ATTEMPTS - 1)
        self.assertEqual(calls[0][1], outbox.STATUS_FAILED)

    async def test_fencer_token_passed_to_every_write(self):
        for outcome in ("accepted", "unknown", "retryable", "failed"):
            calls = await self._run_finish(outcome, attempts=0)
            tok = calls[0][3].get("claim_version")
            self.assertEqual(tok, 3, f"{outcome} 必须带 fencing token 写回")


class TestBackoff(unittest.TestCase):
    def test_backoff_grows_and_caps(self):
        vals = [worker.backoff_seconds(i) for i in range(1, 10)]
        self.assertEqual(vals, sorted(vals))
        self.assertLessEqual(max(vals), worker.RETRY_MAX_SECONDS)
        self.assertGreaterEqual(min(vals), worker.RETRY_BASE_SECONDS)

    def test_backoff_handles_zero_and_garbage(self):
        self.assertGreater(worker.backoff_seconds(0), 0)
        self.assertGreater(worker.backoff_seconds(-5), 0)


class TestOutboxSendLayer(unittest.TestCase):
    def test_action_id_is_deterministic(self):
        from api import outbox_send
        a = outbox_send.action_id("unified_text", "src", "8613", "ethan.dai", "hi")
        b = outbox_send.action_id("unified_text", "src", "8613", "ethan.dai", "hi")
        self.assertEqual(a, b)

    def test_mode_override(self):
        from api import outbox_send
        old = os.environ.get("OUTBOX_DISPATCH_MODE_GREETING_TEXT")
        try:
            os.environ["OUTBOX_DISPATCH_MODE_GREETING_TEXT"] = "worker"
            self.assertEqual(outbox_send.mode_for("greeting_text"), "worker")
        finally:
            if old is None:
                os.environ.pop("OUTBOX_DISPATCH_MODE_GREETING_TEXT", None)
            else:
                os.environ["OUTBOX_DISPATCH_MODE_GREETING_TEXT"] = old

    def test_every_send_path_is_registered(self):
        from api import outbox_send
        # 文档第 5 章要求的"发送入口清单"必须存在
        self.assertGreaterEqual(len(outbox_send.SEND_PATHS), 10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
