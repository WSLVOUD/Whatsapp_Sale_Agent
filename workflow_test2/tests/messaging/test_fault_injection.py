"""Phase 15.3 · 6003 发送丢失/崩溃/重启故障注入（纯离线）。

覆盖计划第三类中的出站部分：
  * Provider 请求失败 / 超时 / 4xx / 5xx / 非 JSON
  * Provider 已发送但本地状态写回失败
  * Outbox 入库失败、commit 结果不确定
  * Worker 崩溃、租约过期、reaper 转 UNKNOWN、重启恢复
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

from dbmysql import outbox           # noqa: E402
from dbmysql import outbox_worker as worker  # noqa: E402
from services import outbox_service  # noqa: E402
from services import crm_state_service  # noqa: E402
import wa_send                       # noqa: E402

from . import fakes                  # noqa: E402

CHAT = "8613@c.us"
RECIPIENT = "ethan.dai"
INSTANCE = "instance163251"


async def enqueue(text="hello", action="biz-1", dispatch="worker", source="crm_manual"):
    return await outbox_service.begin(
        "unified_text", INSTANCE, RECIPIENT, CHAT, "text",
        {"text": text, "source": source},
        business_action_id=action, dispatch=dispatch)


class FaultTestBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self.provider = fakes.FakeProvider()
        self._patcher = fakes.patch_outbox(self.db, self.provider)
        self._patcher.__enter__()

    def tearDown(self):
        self._patcher.__exit__(None, None, None)


class TestProviderOutcomes(FaultTestBase):
    async def test_provider_failed_marks_failed_and_stops(self):
        prep = await enqueue()
        self.provider.result = {"ok": False, "outcome": "failed",
                                "provider_id": "", "error": "HTTP 400: bad number",
                                "http_status": 400}
        await worker.process_once()
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_FAILED)
        self.assertEqual(row["provider_status"], "failed")
        self.assertIn("HTTP 400", row["last_error"])
        self.assertFalse(await worker.process_once())

    async def test_provider_retryable_goes_to_retry_wait(self):
        prep = await enqueue()
        self.provider.result = {"ok": False, "outcome": "retryable",
                                "provider_id": "", "error": "HTTP 503",
                                "http_status": 503}
        await worker.process_once()
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_RETRY_WAIT)
        self.assertIsNotNone(row["next_attempt_at"])
        self.assertIsNone(row["lease_until"])
        self.assertFalse(await worker.process_once(), "退避未到点不能重发")

    async def test_provider_unknown_never_auto_retries(self):
        prep = await enqueue()
        self.provider.result = {"ok": False, "outcome": "unknown",
                                "provider_id": "", "error": "timeout",
                                "http_status": 0}
        await worker.process_once()
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_UNKNOWN)
        self.assertEqual(row["resolution_reason"], "provider_ambiguous")
        row["next_attempt_at"] = datetime.now() - timedelta(seconds=1)
        self.assertFalse(await worker.process_once(), "UNKNOWN 必须人工核查，不能自动重发")
        self.assertEqual(len(self.provider.calls), 1)

    async def test_provider_exception_is_unknown(self):
        prep = await enqueue()
        self.provider.result = TimeoutError("provider read timeout")
        await worker.process_once()
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_UNKNOWN)
        self.assertIn("TimeoutError", row["last_error"])

    async def test_gate_error_fails_closed_without_sending(self):
        prep = await enqueue(source="ai_reply")
        with patch.object(crm_state_service.CrmStateService, "ai_state",
                          side_effect=RuntimeError("crm down")):
            await worker.process_once()
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_FAILED)
        self.assertIn("ai_gate_denied:gate_error", row["last_error"])
        self.assertEqual(self.provider.calls, [])


class TestLocalStateWriteFailure(FaultTestBase):
    async def test_provider_sent_but_mark_fails_then_reaper_unknown(self):
        prep = await enqueue()
        self.db.fail_sql("last_error=%s", times=1)
        await worker.process_once()
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(self.provider.calls, [{"recipient": RECIPIENT,
                                                "phone": CHAT, "text": "hello"}])
        self.assertEqual(row["status"], outbox.STATUS_SENDING,
                         "状态写回失败后记录停在 sending")
        self.assertEqual(row["provider_msg_id"], None)

        # 租约超出宽限期 -> reaper 转 UNKNOWN，不允许再次发送
        row["lease_until"] = datetime.now() - timedelta(seconds=worker.REAPER_GRACE_SECONDS + 5)
        self.assertGreaterEqual(await worker.reap_expired(), 1)
        self.assertEqual(row["status"], outbox.STATUS_UNKNOWN)
        self.assertFalse(await worker.process_once())
        self.assertEqual(len(self.provider.calls), 1, "已发出的消息不能被自动重发")

    async def test_worker_crash_after_claim_becomes_unknown(self):
        prep = await enqueue()
        claimed = await worker._claim()
        self.assertIsNotNone(claimed)
        self.assertEqual(self.db.outbox[prep["oid"]]["status"], outbox.STATUS_SENDING)
        # 进程崩溃：没有发送、也没有写回；重启后新 worker 不能重复领取
        self.assertIsNone(await worker._claim())
        self.assertEqual(self.provider.calls, [])

        self.db.outbox[prep["oid"]]["lease_until"] = (
            datetime.now() - timedelta(seconds=worker.REAPER_GRACE_SECONDS + 1))
        await worker.reap_expired()
        self.assertEqual(self.db.outbox[prep["oid"]]["status"], outbox.STATUS_UNKNOWN)
        self.assertFalse(await worker.process_once())

    async def test_reaper_grace_window_keeps_slow_worker(self):
        prep = await enqueue()
        await worker._claim()
        row = self.db.outbox[prep["oid"]]
        row["lease_until"] = datetime.now() - timedelta(seconds=5)
        self.assertEqual(await worker.reap_expired(), 0)
        self.assertEqual(row["status"], outbox.STATUS_SENDING)

        row["lease_until"] = datetime.now() - timedelta(
            seconds=worker.REAPER_GRACE_SECONDS + 1)
        self.assertEqual(await worker.reap_expired(), 1)
        self.assertEqual(row["status"], outbox.STATUS_UNKNOWN)

    async def test_inline_send_crash_becomes_unknown_not_resent(self):
        prep = await enqueue(dispatch="inline")
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_INLINE_SENDING)
        row["lease_until"] = datetime.now() - timedelta(
            seconds=worker.REAPER_GRACE_SECONDS + 1)
        await worker.reap_expired()
        self.assertEqual(row["status"], outbox.STATUS_UNKNOWN)
        self.assertFalse(await worker.process_once())
        self.assertEqual(self.provider.calls, [])


class TestEnqueueFailure(FaultTestBase):
    async def test_db_down_blocks_send(self):
        self.db.fail_conn = True
        prep = await enqueue(dispatch="inline")
        self.assertFalse(prep["proceed"], "登记失败必须阻断发送")
        self.assertIsNone(prep["oid"])
        self.assertEqual(self.db.outbox, {})

    async def test_enqueue_commit_lost_worker_mode_does_not_double_send(self):
        """Phase 16 · P0：commit-ack-lost 后必须回查，worker 模式不得再 inline 直发。"""
        self.db.commit_mode = "lost"
        prep = await enqueue(dispatch="worker")
        self.assertFalse(prep["proceed"], "无法确认入队状态时不能直发")
        self.assertEqual(prep["reason"], "queued_unknown_verified")
        self.assertIsNotNone(prep["oid"])
        pending = [r for r in self.db.outbox.values()
                   if r["status"] == outbox.STATUS_PENDING]
        self.assertEqual(len(pending), 1, "记录实际已提交，worker 会处理")

        self.db.commit_mode = "ok"
        # 调用方不能直发；worker 只允许发一次
        await worker.process_once()
        self.assertEqual(len(self.provider.calls), 1)
        self.assertEqual(pending[0]["status"], outbox.STATUS_ACCEPTED)

    async def test_enqueue_commit_fail_without_row_blocks_send(self):
        """确认没写进去时也必须阻断，避免绕过 Outbox。"""
        self.db.commit_mode = "fail"
        prep = await enqueue(dispatch="worker")
        self.assertFalse(prep["proceed"])
        self.assertEqual(prep["reason"], "enqueue_failed_not_persisted")
        self.assertIsNone(prep["oid"])
        self.assertEqual(self.db.outbox, {})

    async def test_enqueue_uncertain_and_lookup_down_refuses_inline_send(self):
        """回查也失败时，worker 模式必须 fail-closed（不直发）。"""
        self.db.fail_conn = True
        prep = await enqueue(dispatch="worker")
        self.assertFalse(prep["proceed"])
        self.assertEqual(prep["reason"], "enqueue_uncertain")
        self.assertIsNone(prep["oid"])

    async def test_restart_processes_pending_rows(self):
        prep = await enqueue()
        # 模拟进程整体重启：不保留任何内存状态，直接由新 worker 扫描数据库
        self.assertTrue(await worker.process_once())
        self.assertEqual(self.db.outbox[prep["oid"]]["status"], outbox.STATUS_ACCEPTED)


class TestWorkerSavedRecord(FaultTestBase):
    async def test_worker_writes_saved_record_like_inline(self):
        """Phase 16 · P0 修复：worker 与 inline 共用 sent_record_service.save_sent。

        旧实现 import 不存在的 `api.agent_kickoff._save_sent` 并吞掉 ImportError，
        worker 模式发送成功后不写聊天记录；现在必须写出 archive + conversations。
        """
        prep = await enqueue()
        await worker.process_once()
        self.assertEqual(self.db.outbox[prep["oid"]]["status"], outbox.STATUS_ACCEPTED)
        self.assertEqual(len(self.db.archive), 1)
        self.assertEqual(self.db.archive[0]["chat"], "hello")
        self.assertEqual(len(self.db.conversations), 1)
        self.assertIsNone(self.db.outbox[prep["oid"]]["resolution_reason"])

    async def test_worker_saved_record_failure_is_recoverable(self):
        """写聊天记录失败不能静默：accepted 保留，但打 sent_record_failed 标记。"""
        prep = await enqueue()
        self.db.fail_sql("INSERT INTO chat_history_archive", times=2)
        await worker.process_once()
        row = self.db.outbox[prep["oid"]]
        self.assertEqual(row["status"], outbox.STATUS_ACCEPTED,
                         "Provider 已接受，不能降级为 failed")
        self.assertEqual(row["resolution_reason"], "sent_record_failed")
        self.assertIn("sent_record_failed", row["last_error"] or "")
        self.assertEqual(self.db.archive, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
