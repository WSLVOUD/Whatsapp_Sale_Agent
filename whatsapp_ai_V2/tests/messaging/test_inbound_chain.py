"""Phase 15.2 · 6001 入站正常链路与重复投递（纯离线）。

调用顺序与生产一致：
    provider webhook -> normalize_event -> claim_msg(msg_seen)
    -> durable_event(inbox_events/inbox_messages)
    -> save_to_mysql_async(chat_history_archive/conversations) -> _confirm_msg_seen
    -> durable_worker 投影（补写 legacy，重放时不再新增）
    -> 前端读取（messages_since / chat_history）
"""
import asyncio
import os
import sys
import unittest
from datetime import datetime, timedelta

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import dbchat, durable                    # noqa: E402
from common_func import client_data, durable_worker  # noqa: E402
from common_func.reliability import normalize_event  # noqa: E402

from . import fakes                                # noqa: E402

PHONE = "8613@c.us"
RECIPIENT = "ethan.dai"
INSTANCE = "instance163251"


async def _read_frontend(db):
    """前端两条只读通道：游标增量 + 最近会话。"""
    cursor = await durable.messages_since(after_id=0, phone=PHONE, recipient=RECIPIENT, limit=200)
    history = await dbchat.get_dbchat_history(PHONE, "conversations", list_data=True,
                                              recipient=RECIPIENT)
    return cursor, history


async def _ingest_chain(db, payload, *, legacy=True):
    norm = normalize_event(payload)
    claim = await dbchat.claim_msg(norm["provider_msg_id"], norm["instance"],
                                   event_type=norm["event_type"])
    durable_res = await durable.durable_event(fakes.FakeRequest(payload))
    stored = None
    if legacy:
        stored = await client_data.save_to_mysql_async(fakes.legacy_message(norm))
        if stored is True:
            await dbchat._confirm_msg_seen(norm["provider_msg_id"], norm["instance"])
    return norm, claim, durable_res, stored


class TestNormalInboundChain(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self._patcher = fakes.patch_connections(self.db)
        self._patcher.__enter__()

    def tearDown(self):
        self._patcher.__exit__(None, None, None)

    async def test_receive_claim_persist_project_frontend(self):
        payload = fakes.inbound_payload()
        norm, claim, durable_res, stored = await _ingest_chain(self.db, payload)

        self.assertTrue(claim["fresh"], "首条消息必须被认领")
        self.assertEqual(claim["claim_token"], 1)
        self.assertTrue(durable_res["persisted"])
        self.assertFalse(durable_res["duplicate"])
        self.assertIs(stored, True)

        # claim 在真正入库成功后才确认
        seen = self.db.msg_seen[f"{INSTANCE}:{norm['provider_msg_id']}"]
        self.assertEqual(seen["state"], "processed")
        self.assertEqual(seen["confirmed"], 1)

        # durable 影子 + 规范化消息各一条
        self.assertEqual(len(self.db.inbox_events), 1)
        self.assertEqual(len(self.db.inbox_messages), 1)
        # legacy 归档一条，conversations 一条
        self.assertEqual(len(self.db.archive), 1)
        self.assertEqual(len(self.db.conversations), 1)
        self.assertEqual(self.db.archive[0]["chat"], "hello")

        # 投影在 legacy 已存在时是幂等的，不新增第二条
        self.assertTrue(await durable_worker.process_once())
        self.assertEqual(len(self.db.archive), 1)
        event = next(iter(self.db.inbox_events.values()))
        self.assertEqual(event["status"], "processed")

        cursor, history = await _read_frontend(self.db)
        self.assertTrue(cursor["ok"])
        self.assertEqual(len(cursor["messages"]), 1)
        self.assertEqual(cursor["messages"][0]["chat"], "hello")
        self.assertEqual(history["status"], "success")
        self.assertEqual(len(history["list_data"]), 1)
        self.assertEqual(history["list_data"][0]["chat"], "user: hello")

    async def test_agent_send_task_ack_and_frontend_status(self):
        """持久化后进入发送任务；模拟 Provider 接受 + ACK，前端读到最终状态。"""
        payload = fakes.inbound_payload()
        await _ingest_chain(self.db, payload)

        # 发送任务（6003 outbox 的共享表，这里只模拟 6001 侧可见的状态）
        oid = fakes.seed_outbox(self.db, provider_msg_id="true_out_1", status="accepted")
        ack = await dbchat.provider_ack(instance=INSTANCE, msg_id="true_out_1", status="2")
        self.assertTrue(ack["ok"])
        self.assertEqual(ack["state"], "delivered")
        self.assertEqual(ack["updated"], 1)
        self.assertEqual(self.db.outbox[oid]["status"], "delivered")

        # 前端历史仍然只有客户那一条（发送回显不由本链路重复写入）
        _, history = await _read_frontend(self.db)
        self.assertEqual(len(history["list_data"]), 1)

    async def test_outbound_echo_links_provisional_row_instead_of_duplicating(self):
        """先写临时发送记录，Provider 回显到达后按 msgid 绑定，不产生第二个气泡。"""
        self.db.archive.append({
            "id": self.db.next_id(), "msgid": None, "conversation_id": f"{PHONE}+{RECIPIENT}",
            "phone_number": PHONE, "recipient": RECIPIENT, "chat": "on the way",
            "role": "Ethan", "message_time": datetime.now(), "sender_name": None,
            "filename": None, "quoted_sender": None, "quoted_text": None, "origin": "ai",
        })
        payload = fakes.inbound_payload(msgid="true_echo", event_type="message_create")
        norm = normalize_event(payload)
        stored = await client_data.save_to_mysql_async(
            fakes.legacy_message(norm, role="Ethan", text="on the way"))

        self.assertIs(stored, True)
        self.assertEqual(len(self.db.archive), 1, "已发送回显必须绑定临时行，不能新增气泡")
        self.assertEqual(self.db.archive[0]["msgid"], "true_echo")

    async def test_projection_repairs_missing_legacy_row(self):
        """legacy 写入失败（claim 已成功）后，durable worker 从 inbox 补写归档。"""
        payload = fakes.inbound_payload()
        norm = normalize_event(payload)
        claim = await dbchat.claim_msg(norm["provider_msg_id"], norm["instance"],
                                       event_type=norm["event_type"])
        self.assertTrue(claim["fresh"])
        self.assertTrue((await durable.durable_event(fakes.FakeRequest(payload)))["persisted"])
        # legacy 路径失败：不写 archive
        self.assertEqual(len(self.db.archive), 0)

        # 重启后 durable worker 投影补写
        self.assertTrue(await durable_worker.process_once())
        self.assertEqual(len(self.db.archive), 1)
        self.assertEqual(self.db.archive[0]["chat"], "hello")
        self.assertEqual(self.db.archive[0]["recipient"], RECIPIENT)

        cursor, history = await _read_frontend(self.db)
        self.assertEqual(len(cursor["messages"]), 1)
        self.assertEqual(len(history["list_data"]), 1)


class TestDuplicateDelivery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self._patcher = fakes.patch_connections(self.db)
        self._patcher.__enter__()

    def tearDown(self):
        self._patcher.__exit__(None, None, None)

    async def test_same_instance_same_msgid_only_once(self):
        payload = fakes.inbound_payload()
        first = await _ingest_chain(self.db, payload)
        second = await _ingest_chain(self.db, payload)

        self.assertTrue(first[1]["fresh"])
        self.assertFalse(second[1]["fresh"], "重复投递不能再次触发处理")
        self.assertEqual(second[1]["reason"], "duplicate")
        self.assertTrue(second[2]["duplicate"])
        self.assertIs(second[3], "duplicate")
        self.assertEqual(len(self.db.archive), 1)
        self.assertEqual(len(self.db.conversations), 1)
        self.assertEqual(len(self.db.inbox_messages), 1)

        _, history = await _read_frontend(self.db)
        self.assertEqual(len(history["list_data"]), 1, "重复消息不能重复展示")

    async def test_retry_while_first_delivery_in_flight(self):
        first = await dbchat.claim_msg("false_inflight", INSTANCE)
        self.assertTrue(first["fresh"])
        second = await dbchat.claim_msg("false_inflight", INSTANCE)
        self.assertFalse(second["fresh"])
        self.assertEqual(second["reason"], "in_progress")

    async def test_different_instance_same_msgid_is_isolated_before_archive(self):
        a = fakes.inbound_payload(msgid="true_same", instance="instance111")
        b = fakes.inbound_payload(msgid="true_same", instance="instance222")
        ca = await dbchat.claim_msg("true_same", "instance111")
        cb = await dbchat.claim_msg("true_same", "instance222")
        self.assertTrue(ca["fresh"])
        self.assertTrue(cb["fresh"], "不同实例的相同消息 ID 必须各自认领")
        self.assertIn("instance111:true_same", self.db.msg_seen)
        self.assertIn("instance222:true_same", self.db.msg_seen)

    async def test_different_instance_same_msgid_hits_global_archive_lookup(self):
        """现状冻结：归档去重只看 msgid，会把另一个实例的同号消息误判成重复。

        claim 的 msg_seen key 带了 instance（各自 fresh），但
        `save_to_mysql_async` 的 msgid 去重（common_func/client_data.py:1173）
        不带 instance/recipient，于是 B 实例的正常消息被当成回显丢弃。
        """
        a = fakes.inbound_payload(msgid="true_same", instance="instance111", body="from A")
        await _ingest_chain(self.db, a)
        self.assertEqual(len(self.db.archive), 1)

        claim_b = await dbchat.claim_msg("true_same", "instance222")
        self.assertTrue(claim_b["fresh"], "认领层按 instance 隔离")
        norm_b = normalize_event(
            fakes.inbound_payload(msgid="true_same", instance="instance222", body="from B"))
        stored_b = await client_data.save_to_mysql_async(
            fakes.legacy_message(norm_b, text="from B"))
        self.assertEqual(stored_b, "duplicate")
        self.assertEqual(len(self.db.archive), 1, "当前实现会丢掉 B 实例的这条消息")
        self.assertEqual(self.db.archive[0]["chat"], "from A")

    async def test_same_instance_different_msgid_both_kept(self):
        p1 = fakes.inbound_payload(msgid="false_1", body="one")
        p2 = fakes.inbound_payload(msgid="false_2", body="two")
        r1 = await _ingest_chain(self.db, p1)
        r2 = await _ingest_chain(self.db, p2)
        self.assertTrue(r1[1]["fresh"])
        self.assertTrue(r2[1]["fresh"])
        self.assertEqual([m["chat"] for m in self.db.archive], ["one", "two"])

        _, history = await _read_frontend(self.db)
        self.assertEqual([m["chat"] for m in history["list_data"]],
                         ["user: one", "user: two"], "顺序必须稳定")

    async def test_webhook_timeout_retry_is_idempotent(self):
        payload = fakes.inbound_payload()
        for _ in range(3):
            await _ingest_chain(self.db, payload)
        self.assertEqual(len(self.db.archive), 1)
        self.assertEqual(len(self.db.inbox_events), 1)
        self.assertEqual(len(self.db.inbox_messages), 1)
        self.assertEqual(len(self.db.msg_seen), 1)

    async def test_db_success_but_response_lost_then_retry(self):
        """durable_event 提交已生效但响应丢失：调用方收到 503，重试必须幂等。"""
        payload = fakes.inbound_payload()
        self.db.commit_mode = "lost"
        first = await durable.durable_event(fakes.FakeRequest(payload))
        self.assertEqual(getattr(first, "status_code", 200), 503)
        self.assertEqual(len(self.db.inbox_events), 1)
        self.assertEqual(len(self.db.inbox_messages), 1)

        self.db.commit_mode = "ok"
        retry = await durable.durable_event(fakes.FakeRequest(payload))
        self.assertTrue(retry["persisted"])
        self.assertTrue(retry["duplicate"])
        self.assertEqual(len(self.db.inbox_events), 1, "重试不能重复创建事件")
        self.assertEqual(len(self.db.inbox_messages), 1, "重试不能重复创建消息")

    async def test_claim_commit_lost_recovers_as_fresh(self):
        """Phase 16 · P1：commit-ack-lost 后回查确认已落库 → 直接视为认领成功。"""
        self.db.commit_mode = "lost"
        res = await dbchat.claim_msg("false_lost", INSTANCE)
        self.assertIsInstance(res, dict, "commit 已生效，不应再返回 503")
        self.assertTrue(res["fresh"])
        self.assertEqual(res["reason"], "commit_confirmed")
        self.assertEqual(res["claim_token"], 1)
        self.assertEqual(self.db.msg_seen[f"{INSTANCE}:false_lost"]["state"], "processing")

        # 后续重复投递仍是 in_progress（不会重复处理）
        self.db.commit_mode = "ok"
        retry = await dbchat.claim_msg("false_lost", INSTANCE)
        self.assertFalse(retry["fresh"])
        self.assertEqual(retry["reason"], "in_progress")

        # 租约到期后可由 provider 的再次投递接管
        self.db.msg_seen[f"{INSTANCE}:false_lost"]["lease_until"] = datetime.now() - timedelta(seconds=1)
        recovered = await dbchat.claim_msg("false_lost", INSTANCE)
        self.assertTrue(recovered["fresh"])
        self.assertEqual(recovered["reason"], "recovered")

    async def test_claim_commit_fail_still_returns_503(self):
        """commit 真失败（回滚）时仍必须 fail-closed，不能误报 fresh。"""
        self.db.commit_mode = "fail"
        res = await dbchat.claim_msg("false_fail", INSTANCE)
        self.assertEqual(getattr(res, "status_code", 200), 503)

    async def test_concurrent_same_msgid_claims_once(self):
        results = await asyncio.gather(*[
            dbchat.claim_msg("false_concurrent", INSTANCE) for _ in range(10)
        ])
        fresh = [r for r in results if isinstance(r, dict) and r.get("fresh") is True]
        self.assertEqual(len(fresh), 1, "并发到达的同一条消息只能有一个处理者")
        self.assertEqual(self.db.msg_seen[f"{INSTANCE}:false_concurrent"]["state"], "processing")


class TestMinimalModuleImports(unittest.TestCase):
    def test_message_received_event_type_is_recognized(self):
        norm = normalize_event(fakes.inbound_payload(event_type="message_received"))
        self.assertEqual(norm["direction"], "inbound")


if __name__ == "__main__":
    unittest.main(verbosity=2)
