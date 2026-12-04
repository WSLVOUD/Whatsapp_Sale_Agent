"""Phase 16.4 · 6001 端到端离线链路（接收 → 持久化 → 投影 → 前端 → ACK）。

链路（与生产顺序一致，全部 FakeDB / 无网络）：
    provider webhook -> claim_msg -> durable_event -> save_to_mysql_async
    -> _confirm_msg_seen -> durable_worker 投影 -> messages_since / chat_history
    -> outbox 发送状态 -> provider_ack（sending 阶段 / 乱序 / 失败重试）

6003 的发送段（outbox worker -> Provider -> 写聊天记录）在
`workflow_test2/tests/messaging/test_e2e_phase16.py` 覆盖；两段共同对应计划 §7。
"""
import os
import sys
import unittest
from datetime import datetime, timedelta

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import dbchat, durable, provider_ack_v2  # noqa: E402
from common_func import client_data, durable_worker  # noqa: E402
from common_func.reliability import normalize_event  # noqa: E402

from . import fakes  # noqa: E402

PHONE = "8613@c.us"
RECIPIENT = "ethan.dai"
INSTANCE = "instance163251"


class TestEndToEndPhase16(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self._patcher = fakes.patch_connections(self.db)
        self._patcher.__enter__()

    def tearDown(self):
        self._patcher.__exit__(None, None, None)

    async def _ingest(self, payload=None):
        payload = payload or fakes.inbound_payload()
        norm = normalize_event(payload)
        claim = await dbchat.claim_msg(norm["provider_msg_id"], norm["instance"],
                                       event_type=norm["event_type"])
        durable_res = await durable.durable_event(fakes.FakeRequest(payload))
        stored = await client_data.save_to_mysql_async(fakes.legacy_message(norm))
        if stored is True:
            await dbchat._confirm_msg_seen(norm["provider_msg_id"], norm["instance"])
        return norm, claim, durable_res, stored

    async def test_happy_path_and_ack_from_sending(self):
        norm, claim, durable_res, stored = await self._ingest()
        self.assertTrue(claim["fresh"])
        self.assertTrue(durable_res["persisted"])
        self.assertIs(stored, True)
        self.assertEqual(len(self.db.archive), 1)
        self.assertEqual(len(self.db.conversations), 1)
        self.assertTrue(await durable_worker.process_once())

        # 前端增量读取
        cursor = await durable.messages_since(after_id=0, phone=PHONE,
                                              recipient=RECIPIENT, limit=200)
        self.assertTrue(cursor["ok"])
        self.assertEqual([m["chat"] for m in cursor["messages"]], ["hello"])

        # 发送中（sending）先收到 delivered：不能丢
        oid = fakes.seed_outbox(self.db, provider_msg_id="true_out_e2e", status="sending")
        delivered = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_out_e2e", status="2")
        self.assertEqual(delivered["updated"], 1)
        self.assertEqual(self.db.outbox[oid]["status"], "delivered")
        read = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_out_e2e", status="3")
        self.assertEqual(read["updated"], 1)
        self.assertEqual(self.db.outbox[oid]["status"], "read")

    async def test_duplicate_delivery_is_idempotent(self):
        payload = fakes.inbound_payload()
        await self._ingest(payload)
        # 同 instance 同 msgid 再投递：不重复处理 / 不重复写
        norm = normalize_event(payload)
        again = await dbchat.claim_msg(norm["provider_msg_id"], norm["instance"],
                                       event_type=norm["event_type"])
        self.assertFalse(again["fresh"])
        self.assertTrue(await durable_worker.process_once())
        self.assertEqual(len(self.db.archive), 1)
        self.assertEqual(len(self.db.conversations), 1)

    async def test_dlq_recovery_and_ack_retry(self):
        # 1) 投影失败 → 退避 → 恢复
        payload = fakes.inbound_payload()
        await self._ingest(payload)
        self.db.fail_sql("INSERT INTO chat_history_archive")
        # 已由 legacy 写入归档，投影只做幂等检查；先清空 inbox_messages 模拟缺失
        key = next(iter(self.db.inbox_messages))
        inbox_row = self.db.inbox_messages.pop(key)
        self.assertFalse(await durable_worker.process_once())
        event = next(iter(self.db.inbox_events.values()))
        self.assertEqual(event["status"], "failed")
        event["next_attempt_at"] = datetime.now() - timedelta(seconds=1)
        self.db.clear_failures()
        self.db.inbox_messages[key] = inbox_row
        self.assertTrue(await durable_worker.process_once())

        # 2) ACK 更新 commit 失败 → 重试推进
        oid = fakes.seed_outbox(self.db, provider_msg_id="true_out_2", status="accepted")
        self.db.commit_mode = "fail"
        failed = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_out_2", status="2")
        self.assertEqual(getattr(failed, "status_code", 200), 503)
        self.db.commit_mode = "ok"
        retry = await provider_ack_v2.provider_ack_v2(
            instance=INSTANCE, msg_id="true_out_2", status="2")
        self.assertFalse(retry["duplicate"])
        self.assertEqual(self.db.outbox[oid]["status"], "delivered")


if __name__ == "__main__":
    unittest.main()
