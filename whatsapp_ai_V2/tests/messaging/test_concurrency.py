"""Phase 15.2/15.3 · 6001 并发与 fencing（纯离线）。

Fake DB 对 INSERT IGNORE / 行级领取做了原子实现，用来近似 MySQL 的
唯一约束和 SELECT ... FOR UPDATE；不依赖真实数据库死锁/隔离级别。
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

from api import dbchat, durable, provider_ack_v2  # noqa: E402
from common_func import client_data, durable_worker  # noqa: E402
from common_func.reliability import normalize_event  # noqa: E402

from . import fakes  # noqa: E402

PHONE = "8613@c.us"
RECIPIENT = "ethan.dai"
INSTANCE = "instance163251"


class ConcurrencyTestBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self._patcher = fakes.patch_connections(self.db)
        self._patcher.__enter__()

    def tearDown(self):
        self._patcher.__exit__(None, None, None)

    async def ingest(self, payload):
        norm = normalize_event(payload)
        claim = await dbchat.claim_msg(norm["provider_msg_id"], norm["instance"],
                                       event_type=norm["event_type"])
        durable_res = await durable.durable_event(fakes.FakeRequest(payload))
        stored = await client_data.save_to_mysql_async(fakes.legacy_message(norm))
        if stored is True:
            await dbchat._confirm_msg_seen(norm["provider_msg_id"], norm["instance"])
        return claim, durable_res, stored


class TestConcurrentInbound(ConcurrencyTestBase):
    async def test_same_msgid_concurrent_claims_once(self):
        results = await asyncio.gather(*[
            dbchat.claim_msg("false_same", INSTANCE) for _ in range(8)
        ])
        fresh = [r for r in results if isinstance(r, dict) and r.get("fresh") is True]
        self.assertEqual(len(fresh), 1)
        reasons = {r.get("reason") for r in results if isinstance(r, dict) and not r.get("fresh")}
        self.assertTrue(reasons <= {"in_progress", "duplicate"}, reasons)

    async def test_same_conversation_many_messages_all_persisted(self):
        payloads = [fakes.inbound_payload(msgid=f"false_{i}", body=f"msg-{i}")
                    for i in range(6)]
        results = await asyncio.gather(*[self.ingest(p) for p in payloads])
        self.assertTrue(all(r[0]["fresh"] for r in results))
        self.assertTrue(all(r[2] is True for r in results))
        self.assertEqual(len(self.db.archive), 6)
        self.assertEqual(len(self.db.conversations), 6)
        self.assertEqual(sorted(m["chat"] for m in self.db.archive),
                         [f"msg-{i}" for i in range(6)])

        history = await dbchat.get_dbchat_history(PHONE, "conversations",
                                                  list_data=True, limit=100,
                                                  recipient=RECIPIENT)
        self.assertEqual(len(history["list_data"]), 6)
        self.assertEqual(history["list_data"],
                         sorted(history["list_data"], key=lambda m: m["chat"]),
                         "同一会话的消息顺序必须稳定（不交叉错乱）")

    async def test_different_instances_concurrent_are_isolated(self):
        results = await asyncio.gather(*[
            dbchat.claim_msg("false_same", f"instance{i}") for i in range(5)
        ])
        self.assertTrue(all(r["fresh"] for r in results))
        self.assertEqual(len(self.db.msg_seen), 5)

    async def test_concurrent_recovery_is_fenced_to_one_winner(self):
        key = f"{INSTANCE}:false_race"
        self.db.msg_seen[key] = {
            "msgid": key, "instance": INSTANCE, "state": "processing",
            "confirmed": 0, "attempts": 1, "claim_version": 4,
            "lease_until": datetime.now() - timedelta(seconds=1), "last_error": None,
            "created_at": datetime.now() - timedelta(minutes=10),
        }
        results = await asyncio.gather(
            dbchat.claim_msg("false_race", INSTANCE),
            dbchat.claim_msg("false_race", INSTANCE),
        )
        fresh = [r for r in results if r.get("fresh") is True]
        self.assertEqual(len(fresh), 1, "租约恢复必须只有一个胜者")
        loser = [r for r in results if not r.get("fresh")][0]
        self.assertIn(loser.get("reason"), ("race_lost", "in_progress"))
        self.assertEqual(self.db.msg_seen[key]["claim_version"], 5)

    async def test_concurrent_durable_workers_process_event_once(self):
        payload = fakes.inbound_payload()
        self.assertTrue((await durable.durable_event(fakes.FakeRequest(payload)))["persisted"])
        results = await asyncio.gather(*[durable_worker.process_once() for _ in range(5)])
        self.assertEqual(results.count(True), 1, "同一 inbox 事件只能被一个 worker 处理")
        self.assertEqual(len(self.db.archive), 1)


class TestConcurrentAck(ConcurrencyTestBase):
    async def test_concurrent_duplicate_ack_updates_once(self):
        oid = fakes.seed_outbox(self.db, provider_msg_id="true_p1", status="accepted")
        results = await asyncio.gather(*[
            provider_ack_v2.provider_ack_v2(instance=INSTANCE, msg_id="true_p1", status="2")
            for _ in range(5)
        ])
        self.assertEqual(len(self.db.receipts), 1)
        self.assertEqual(len([r for r in results if not r.get("duplicate")]), 1)
        self.assertEqual(self.db.outbox[oid]["status"], "delivered")
        self.assertEqual(sum(r.get("updated", 0) for r in results), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
