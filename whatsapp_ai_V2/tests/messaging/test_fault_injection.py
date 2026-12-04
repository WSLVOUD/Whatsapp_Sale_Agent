"""Phase 15.3 · 6001 消息丢失 / ACK 故障注入（纯离线）。

覆盖计划第三类（数据库中断、inbox 部分失败、投影失败、崩溃重启）与
ACK 更新失败 / 乱序 / 重复。所有断言以当前代码行为为准；暴露出的
真实缺陷记录在 Phase 15 报告中，测试本身不要求业务代码修改。
"""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import dbchat, durable, provider_ack_v2   # noqa: E402
from common_func import client_data, durable_worker, legacy_projection, receipt_dedupe  # noqa: E402
from common_func.reliability import normalize_event  # noqa: E402

from . import fakes  # noqa: E402

PHONE = "8613@c.us"
RECIPIENT = "ethan.dai"
INSTANCE = "instance163251"


def _status(res):
    return getattr(res, "status_code", 200)


def _body(res):
    if hasattr(res, "body"):
        return json.loads(res.body)
    return res


class FaultTestBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self._patcher = fakes.patch_connections(self.db)
        self._patcher.__enter__()
        self._missing_until = receipt_dedupe._table_missing_until
        receipt_dedupe._table_missing_until = 0.0

    def tearDown(self):
        receipt_dedupe._table_missing_until = self._missing_until
        self._patcher.__exit__(None, None, None)


class TestDurableIngressFaults(FaultTestBase):
    async def test_db_connection_down_returns_503(self):
        self.db.fail_conn = True
        res = await durable.durable_event(fakes.FakeRequest(fakes.inbound_payload()))
        self.assertEqual(_status(res), 503)
        self.assertFalse(_body(res)["persisted"])

    async def test_inbox_events_insert_failure_persists_nothing(self):
        self.db.fail_sql("INSERT IGNORE INTO inbox_events")
        res = await durable.durable_event(fakes.FakeRequest(fakes.inbound_payload()))
        self.assertEqual(_status(res), 503)
        self.assertEqual(self.db.inbox_events, {})
        self.assertEqual(self.db.inbox_messages, {})

    async def test_inbox_events_ok_but_inbox_messages_fail_is_atomic(self):
        """同一事务：inbox_messages 写失败时 inbox_events 必须一起回滚。"""
        self.db.fail_sql("INSERT INTO inbox_messages")
        res = await durable.durable_event(fakes.FakeRequest(fakes.inbound_payload()))
        self.assertEqual(_status(res), 503)
        self.assertEqual(self.db.inbox_events, {}, "不能留下有事件、没消息的半成品")
        self.assertEqual(self.db.inbox_messages, {})

    async def test_commit_failure_rolls_back_and_returns_503(self):
        self.db.commit_mode = "fail"
        res = await durable.durable_event(fakes.FakeRequest(fakes.inbound_payload()))
        self.assertEqual(_status(res), 503)
        self.assertEqual(self.db.inbox_events, {})
        self.assertEqual(self.db.inbox_messages, {})

    async def test_commit_ack_lost_is_recovered_by_retry(self):
        payload = fakes.inbound_payload()
        self.db.commit_mode = "lost"
        first = await durable.durable_event(fakes.FakeRequest(payload))
        self.assertEqual(_status(first), 503)
        self.assertEqual(len(self.db.inbox_events), 1)

        self.db.commit_mode = "ok"
        retry = await durable.durable_event(fakes.FakeRequest(payload))
        self.assertTrue(retry["persisted"])
        self.assertTrue(retry["duplicate"])
        self.assertEqual(len(self.db.inbox_events), 1)
        self.assertEqual(len(self.db.inbox_messages), 1)


class TestProjectionRecovery(FaultTestBase):
    async def _persist_only(self, payload):
        self.assertTrue((await durable.durable_event(fakes.FakeRequest(payload)))["persisted"])

    async def test_projection_failure_marks_event_failed_then_restart_recovers(self):
        payload = fakes.inbound_payload()
        await self._persist_only(payload)
        key = next(iter(self.db.inbox_messages))
        inbox_row = self.db.inbox_messages.pop(key)  # 模拟消息行暂不可读

        self.assertFalse(await durable_worker.process_once())
        event = next(iter(self.db.inbox_events.values()))
        self.assertEqual(event["status"], "failed")
        self.assertEqual(event["attempts"], 1)
        # Phase 16 · P1：失败后必须进入退避，不能立刻重试
        self.assertIsNotNone(event["next_attempt_at"])
        self.assertGreater(event["next_attempt_at"], datetime.now())

        # 修复后（数据回填 / 重启后的 worker）在退避到点后继续处理
        event["next_attempt_at"] = datetime.now() - timedelta(seconds=1)
        self.db.inbox_messages[key] = inbox_row
        self.assertTrue(await durable_worker.process_once())
        event = next(iter(self.db.inbox_events.values()))
        self.assertEqual(event["status"], "processed")
        self.assertEqual(len(self.db.archive), 1)

    async def test_projection_crash_mid_write_rolls_back_archive(self):
        payload = fakes.inbound_payload()
        await self._persist_only(payload)
        self.db.fail_sql("INSERT INTO chat_history_archive")
        self.assertFalse(await durable_worker.process_once())
        self.assertEqual(self.db.archive, [], "投影抛异常时不能留下半条归档")

        self.db.clear_failures()
        event = next(iter(self.db.inbox_events.values()))
        event["next_attempt_at"] = datetime.now() - timedelta(seconds=1)
        self.assertTrue(await durable_worker.process_once())
        self.assertEqual(len(self.db.archive), 1)

    async def test_repeated_projection_failure_goes_to_dlq_and_stops(self):
        payload = fakes.inbound_payload()
        await self._persist_only(payload)
        key = next(iter(self.db.inbox_messages))
        inbox_row = self.db.inbox_messages.pop(key)

        for _ in range(durable_worker.MAX_ATTEMPTS):
            await durable_worker.process_once()
            event = next(iter(self.db.inbox_events.values()))
            event["next_attempt_at"] = datetime.now() - timedelta(seconds=1)
        event = next(iter(self.db.inbox_events.values()))
        self.assertEqual(event["status"], "dlq")
        self.assertEqual(event["attempts"], durable_worker.MAX_ATTEMPTS)

        # DLQ 不会被自动重领：即使数据恢复也要人工处理
        self.db.inbox_messages[key] = inbox_row
        self.assertFalse(await durable_worker.process_once())
        self.assertEqual(len(self.db.archive), 0)

        # Phase 16 · P1：DLQ 有显式恢复出口，不是永久黑洞
        self.assertTrue(await durable_worker.requeue(event["id"]))
        self.assertEqual(event["status"], "received")
        self.assertTrue(await durable_worker.process_once())
        self.assertEqual(event["status"], "processed")
        self.assertEqual(len(self.db.archive), 1)

    async def test_expired_processing_lease_is_reclaimed(self):
        payload = fakes.inbound_payload()
        await self._persist_only(payload)
        event = next(iter(self.db.inbox_events.values()))
        event["status"] = "processing"
        event["attempts"] = 1
        event["lease_until"] = datetime.now() - timedelta(seconds=1)
        self.assertTrue(await durable_worker.process_once())
        self.assertEqual(event["status"], "processed")

    async def test_persisted_success_then_agent_failure_is_not_reprocessed(self):
        """入库+确认后 Agent 失败：至少不会被重复处理（消息本身不丢）。"""
        payload = fakes.inbound_payload()
        norm = normalize_event(payload)
        self.assertTrue((await dbchat.claim_msg(norm["provider_msg_id"],
                                                norm["instance"],
                                                event_type=norm["event_type"]))["fresh"])
        self.assertTrue((await durable.durable_event(fakes.FakeRequest(payload)))["persisted"])
        self.assertIs(await client_data.save_to_mysql_async(fakes.legacy_message(norm)), True)
        await dbchat._confirm_msg_seen(norm["provider_msg_id"], norm["instance"])

        agent_error = None
        try:
            raise RuntimeError("agent timeout")   # 模拟 Agent 处理失败
        except RuntimeError as exc:
            agent_error = exc
        self.assertIsNotNone(agent_error)

        # Provider 重投：claim 已确认，不会再触发一次 AI
        retry = await dbchat.claim_msg(norm["provider_msg_id"], norm["instance"])
        self.assertFalse(retry["fresh"])
        self.assertEqual(retry["reason"], "duplicate")
        self.assertEqual(len(self.db.archive), 1)
        self.assertEqual(self.db.msg_seen[f"{INSTANCE}:{norm['provider_msg_id']}"]["state"],
                         "processed")


class TestAckFaults(FaultTestBase):
    def seed(self, status="accepted", provider_msg_id="true_p1"):
        oid = fakes.seed_outbox(self.db, provider_msg_id=provider_msg_id, status=status)
        return oid

    async def test_old_ack_update_failure_returns_503_and_retry_succeeds(self):
        oid = self.seed("accepted")
        self.db.fail_sql("UPDATE outbox_messages")
        res = await dbchat.provider_ack(instance=INSTANCE, msg_id="true_p1", status="2")
        self.assertEqual(_status(res), 503)
        self.assertEqual(self.db.outbox[oid]["status"], "accepted")

        self.db.clear_failures()
        res = await dbchat.provider_ack(instance=INSTANCE, msg_id="true_p1", status="2")
        self.assertTrue(res["ok"])
        self.assertEqual(self.db.outbox[oid]["status"], "delivered")

    async def test_ack_v2_update_failure_rolls_back_dedupe_and_retry_succeeds(self):
        """Phase 16 · P0 修复：去重与状态更新同一事务，更新失败不消耗去重键。"""
        oid = self.seed("accepted")
        self.db.fail_sql("UPDATE outbox_messages")
        first = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="2")
        self.assertEqual(_status(first), 503)
        self.assertEqual(self.db.outbox[oid]["status"], "accepted")
        self.assertEqual(self.db.receipts, {}, "失败的更新不能留下去重记录")

        self.db.clear_failures()
        retry = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="2")
        self.assertTrue(retry["ok"])
        self.assertFalse(retry["duplicate"], "重试不能被上次失败的去重记录拦住")
        self.assertEqual(retry["updated"], 1)
        self.assertEqual(self.db.outbox[oid]["status"], "delivered")

    async def test_dedupe_table_missing_falls_back_to_monotonic_update(self):
        oid = self.seed("accepted")
        self.db.fail_sql("INSERT IGNORE INTO provider_receipt_events",
                         exc=RuntimeError(1146, "table missing"))
        res = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="2")
        self.assertTrue(res["ok"])
        self.assertFalse(res["duplicate"])
        self.assertEqual(self.db.outbox[oid]["status"], "delivered")

    async def test_ack_status_advances_monotonically(self):
        oid = self.seed("accepted")
        self.assertEqual((await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="2"))["updated"], 1)
        self.assertEqual((await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="3"))["updated"], 1)
        self.assertEqual(self.db.outbox[oid]["status"], "read")

        # 迟到的 delivered 回执不能回退 read
        late = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="2")
        self.assertEqual(late["updated"], 0)
        self.assertEqual(self.db.outbox[oid]["status"], "read")

    async def test_duplicate_ack_only_processed_once(self):
        oid = self.seed("accepted")
        first = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="2")
        second = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="2")
        self.assertFalse(first["duplicate"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(len(self.db.receipts), 1)
        self.assertEqual(self.db.outbox[oid]["status"], "delivered")

    async def test_ack_for_unknown_msg_id_updates_nothing(self):
        res = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="nope", status="3")
        self.assertTrue(res["ok"])
        self.assertEqual(res["updated"], 0)

    async def test_ack_invalid_status_is_ignored(self):
        res = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="garbage")
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "invalid_args")

    async def test_ack_arrives_before_send_status_write_is_not_dropped(self):
        """Phase 16 · P1 修复：sending 阶段到达的 delivered 必须保留，且不被迟到的 accepted 覆盖。"""
        oid = self.seed("sending")
        delivered = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="2")
        self.assertEqual(delivered["updated"], 1)
        self.assertEqual(self.db.outbox[oid]["status"], "delivered")

        # 迟到的 read 仍可单调推进；accepted 不得覆盖 delivered/read 的守卫
        # 在 6003 outbox.mark 的单测里覆盖（跨服务避免包名冲突）。
        read = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="3")
        self.assertEqual(read["updated"], 1)
        self.assertEqual(self.db.outbox[oid]["status"], "read")

    async def test_ack_db_down_returns_503(self):
        self.seed("accepted")
        self.db.fail_conn = True
        old = await dbchat.provider_ack(instance=INSTANCE, msg_id="true_p1", status="2")
        v2 = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_p1", status="2")
        self.assertEqual(_status(old), 503)
        self.assertEqual(_status(v2), 503)

    async def test_failed_ack_only_records_provider_status(self):
        oid = self.seed("accepted")
        res = await dbchat.provider_ack(instance=INSTANCE, msg_id="true_p1", status="-1")
        self.assertTrue(res["ok"])
        self.assertEqual(self.db.outbox[oid]["status"], "accepted",
                         "failed 回执不能倒退主状态机")
        self.assertEqual(self.db.outbox[oid]["provider_status"], "failed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
