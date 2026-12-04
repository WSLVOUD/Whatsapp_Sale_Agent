"""Phase 16 · 6001 消息可靠性修复回归（纯离线 FakeDB）。

覆盖：
  * P0-2：ACK v2 去重与状态更新同一事务；commit 失败一起回滚，重试可推进；
  * P1-5：sending 阶段 ACK 不再丢弃；delivered/read 单调推进；
  * P1-6：claim commit-ack-lost 回查确认；commit 真失败仍 503；
  * P1-7：durable_worker 失败退避 + fencing + DLQ 显式恢复；
  * P1-4：archive 去重按 msgid + conversation_id，避免跨会话误判；
  * P2-9：receipt_dedupe 表缺失后按时间重试，不进程级永久关闭。
"""
import asyncio
import os
import sys
import unittest
from datetime import datetime, timedelta

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(_HERE)
if _V2 not in sys.path:
    sys.path.insert(0, _V2)

from api import dbchat, provider_ack_v2                       # noqa: E402
from common_func import client_data, durable_worker, receipt_dedupe  # noqa: E402
from common_func.reliability import normalize_event           # noqa: E402

# 直接按文件路径加载 6001 的 fakes，避免与 6003 的 `tests.messaging` 包名冲突。
import importlib.util as _ilu                                # noqa: E402

_spec = _ilu.spec_from_file_location(
    "phase16_6001_fakes", os.path.join(_V2, "tests", "messaging", "fakes.py"))
fakes = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(fakes)

INSTANCE = "instance163251"
PHONE = "8613@c.us"
RECIPIENT = "ethan.dai"


class Phase16Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self._patcher = fakes.patch_connections(self.db)
        self._patcher.__enter__()
        self._missing_until = receipt_dedupe._table_missing_until
        receipt_dedupe._table_missing_until = 0.0

    def tearDown(self):
        receipt_dedupe._table_missing_until = self._missing_until
        self._patcher.__exit__(None, None, None)


class TestAckTransaction(Phase16Base):
    def seed(self, status="accepted", provider_msg_id="true_p1"):
        return fakes.seed_outbox(self.db, provider_msg_id=provider_msg_id,
                                 status=status)

    async def test_commit_failure_rolls_back_dedupe_and_retry_advances(self):
        oid = self.seed("accepted")
        self.db.commit_mode = "fail"
        res = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="2")
        self.assertEqual(getattr(res, "status_code", 200), 503)
        self.assertEqual(self.db.receipts, {}, "失败事务不能留下去重记录")
        self.assertEqual(self.db.outbox[oid]["status"], "accepted")

        self.db.commit_mode = "ok"
        retry = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="2")
        self.assertTrue(retry["ok"])
        self.assertFalse(retry["duplicate"])
        self.assertEqual(retry["updated"], 1)
        self.assertEqual(self.db.outbox[oid]["status"], "delivered")

    async def test_commit_ack_lost_keeps_state_and_retry_is_idempotent(self):
        oid = self.seed("accepted")
        self.db.commit_mode = "lost"
        res = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="2")
        self.assertEqual(getattr(res, "status_code", 200), 503)
        # 事务实际已提交：状态推进 + 去重记录都在
        self.assertEqual(self.db.outbox[oid]["status"], "delivered")
        self.assertEqual(len(self.db.receipts), 1)

        self.db.commit_mode = "ok"
        retry = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="2")
        self.assertTrue(retry["ok"])
        self.assertTrue(retry["duplicate"])
        self.assertEqual(self.db.outbox[oid]["status"], "delivered")

    async def test_dedupe_write_failure_degrades_but_ack_still_updates(self):
        """非 1146 的去重写入失败：降级为纯状态单调，不阻断 ACK。"""
        oid = self.seed("accepted")
        self.db.fail_sql("INSERT IGNORE INTO provider_receipt_events",
                         exc=RuntimeError("boom"))
        res = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="2")
        self.assertTrue(res["ok"])
        self.assertFalse(res["duplicate"])
        self.assertEqual(res["updated"], 1)
        self.assertEqual(self.db.outbox[oid]["status"], "delivered")
        self.assertEqual(self.db.receipts, {})

    async def test_ack_before_outbox_row_is_not_permanently_lost(self):
        """ACK 早于 outbox 记录：不能留下去重记录，记录出现后重试必须能推进。"""
        res = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_late", status="2")
        self.assertEqual(res["updated"], 0)
        self.assertFalse(res["duplicate"])
        self.assertEqual(self.db.receipts, {}, "没有目标行时不能吃掉去重键")

        oid = self.seed("accepted", provider_msg_id="true_late")
        retry = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_late", status="2")
        self.assertFalse(retry["duplicate"])
        self.assertEqual(retry["updated"], 1)
        self.assertEqual(self.db.outbox[oid]["status"], "delivered")

    async def test_sending_stage_ack_advances_and_late_accepted_is_guarded(self):
        oid = self.seed("sending")
        delivered = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="2")
        self.assertEqual(delivered["updated"], 1)
        self.assertEqual(self.db.outbox[oid]["status"], "delivered")

        # 之后 legacy accepted 回执只写 provider_status，不回退主状态
        late = await dbchat.provider_ack(instance=INSTANCE, msg_id="true_p1",
                                         status="1")
        self.assertTrue(late["ok"])
        self.assertEqual(self.db.outbox[oid]["status"], "delivered")

        read = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="3")
        self.assertEqual(read["updated"], 1)
        self.assertEqual(self.db.outbox[oid]["status"], "read")


class TestDurableWorkerPhase16(Phase16Base):
    async def _persist(self):
        from api import durable
        self.assertTrue((await durable.durable_event(
            fakes.FakeRequest(fakes.inbound_payload())))["persisted"])

    async def test_backoff_sets_next_attempt_and_fencing(self):
        await self._persist()
        self.db.fail_sql("INSERT INTO chat_history_archive")
        self.assertFalse(await durable_worker.process_once())
        event = next(iter(self.db.inbox_events.values()))
        self.assertEqual(event["status"], "failed")
        self.assertEqual(event["claim_version"], 1)
        self.assertIsNotNone(event["next_attempt_at"])
        self.assertGreater(event["next_attempt_at"], datetime.now())

        # 退避未到点：领不到
        self.assertFalse(await durable_worker.process_once())

    async def test_stale_worker_cannot_finish_new_claim(self):
        await self._persist()
        event = next(iter(self.db.inbox_events.values()))
        # 模拟旧 worker 持有的 token 已过期
        await durable_worker._finish(event["id"], True, token=999)
        self.assertEqual(event["status"], "received")

    async def test_dlq_requeue_is_explicit_recovery_exit(self):
        await self._persist()
        event = next(iter(self.db.inbox_events.values()))
        event.update(status="dlq", attempts=durable_worker.MAX_ATTEMPTS)
        self.assertTrue(await durable_worker.requeue(event["id"]))
        self.assertEqual(event["status"], "received")
        self.assertEqual(event["attempts"], 0)
        self.assertTrue(await durable_worker.process_once())
        self.assertEqual(event["status"], "processed")


class TestArchiveDedupeScope(Phase16Base):
    def _message(self, msgid="false_x", recipient=RECIPIENT):
        return {
            "msg_id": msgid,
            "phone_number": PHONE,
            "chat": "hello",
            "role": "user",
            "time": datetime.now().isoformat(),
            "conversation_id": f"{PHONE}+{recipient}",
            "recipient": recipient,
            "sender_name": "",
            "filename": None,
            "quoted_sender": None,
            "quoted_text": None,
            "origin": "customer",
        }

    async def test_same_msgid_same_conversation_is_duplicate(self):
        first = await client_data.save_to_mysql_async(self._message())
        self.assertTrue(first)
        second = await client_data.save_to_mysql_async(self._message())
        self.assertEqual(second, "duplicate")
        self.assertEqual(len(self.db.archive), 1)

    async def test_same_msgid_different_conversation_not_duplicate(self):
        first = await client_data.save_to_mysql_async(self._message())
        self.assertTrue(first)
        other = await client_data.save_to_mysql_async(
            self._message(recipient="johnny"))
        self.assertIs(other, True, "不同会话（instance 归属）不能被误判为重复")
        self.assertEqual(len(self.db.archive), 2)

    async def test_concurrent_archive_same_msgid_single_row(self):
        """单进程并发归档（FakeDB 串行化语句）：同一消息只落一行。

        注意：生产跨进程并发仍依赖数据库层约束；`chat_history_archive` 没有
        msgid 唯一键（本阶段不改 Schema），该残余风险记录在报告 §14.11。
        """
        results = await asyncio.gather(
            *[client_data.save_to_mysql_async(self._message()) for _ in range(4)])
        self.assertIn(True, results)
        self.assertEqual(len(self.db.archive), 1)
        self.assertEqual([r for r in results if r == "duplicate"].__len__(), 3)


class TestReceiptDedupeRecovery(Phase16Base):
    async def test_table_missing_is_retried_not_permanent(self):
        self.db.fail_sql("INSERT IGNORE INTO provider_receipt_events",
                         exc=RuntimeError(1146, "table missing"))
        res = await receipt_dedupe.record(INSTANCE, "true_p1", "delivered")
        self.assertIsNone(res)
        self.assertGreater(receipt_dedupe._table_missing_until, 0.0)

        # 模拟重试窗口到期：故障恢复后去重自动重新启用
        receipt_dedupe._table_missing_until = 0.0
        self.assertTrue(await receipt_dedupe.record(INSTANCE, "true_p1", "delivered"))
        self.assertFalse(await receipt_dedupe.record(INSTANCE, "true_p1", "delivered"))


if __name__ == "__main__":
    unittest.main()
