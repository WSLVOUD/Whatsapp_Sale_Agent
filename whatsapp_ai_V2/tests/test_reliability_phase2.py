"""Phase 2/3/4 可靠性测试：claim 状态机、对账缺口、离线 ACK。

全部用内存假实现，不连 MySQL / Redis，不发网络请求。
"""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

import api.dbchat as dbchat                    # noqa: E402
from common_func import msg_reconcile         # noqa: E402


# --------------------------------------------------------------------------
# 假 MySQL
# --------------------------------------------------------------------------
class FakeCursor:
    def __init__(self, state):
        self.state = state
        self.rowcount = 0
        self._row = None
        self._rows = []

    async def execute(self, sql, args=None):
        s = " ".join(str(sql).split())
        args = args or ()
        rows = self.state["rows"]
        self.rowcount = 0
        self._row = None
        self._rows = []

        if s.startswith("CREATE TABLE IF NOT EXISTS msg_seen"):
            return
        if s.startswith("INSERT IGNORE INTO msg_seen"):
            key, instance = args[0], args[1]
            if key in rows:
                self.rowcount = 0
            else:
                rows[key] = {
                    "state": "received", "confirmed": 0, "attempts": 0,
                    "claim_version": 0, "lease_until": None,
                    "created_at": datetime.now(), "instance": instance,
                }
                self.rowcount = 1
            return
        if s.startswith("UPDATE msg_seen SET state='processing'") and "last_error=NULL" not in s:
            lease, key = args[0], args[1]
            r = rows[key]
            r.update(state="processing", attempts=r["attempts"] + 1,
                     claim_version=r["claim_version"] + 1, lease_until=lease)
            self.rowcount = 1
            return
        if s.startswith("SELECT claim_version FROM msg_seen"):
            key = args[0]
            self._row = {"claim_version": rows[key]["claim_version"]}
            return
        if s.startswith("SELECT state, confirmed, lease_until"):
            key = args[0]
            self._row = dict(rows.get(key) or {})
            return
        if s.startswith("SELECT id FROM chat_history_archive"):
            self._row = {"id": 1} if self.state["archived"] else None
            return
        if s.startswith("UPDATE msg_seen SET confirmed=1"):
            # 新签名按 instance 精确匹配；旧签名按后缀
            key = args[0]
            if key in rows:
                rows[key].update(confirmed=1, state="processed")
            else:
                for k, r in rows.items():
                    if k.split(":", 1)[-1] == key:
                        r.update(confirmed=1, state="processed")
            self.rowcount = 1
            return
        if s.startswith("UPDATE msg_seen SET state='failed'"):
            rows[args[0]].update(state="failed")
            self.rowcount = 1
            return
        if s.startswith("UPDATE msg_seen SET state='processing'") and "last_error=NULL" in s:
            lease, key, version = args[0], args[1], args[2]
            r = rows[key]
            if r["claim_version"] == version:
                r.update(state="processing", attempts=r["attempts"] + 1,
                         claim_version=version + 1, lease_until=lease)
                self.rowcount = 1
            else:
                self.rowcount = 0
            return
        raise AssertionError(f"未模拟的 SQL: {s[:80]}")

    async def fetchone(self):
        return self._row

    async def fetchall(self):
        return self._rows

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class FakeConn:
    def __init__(self, state):
        self.state = state

    def cursor(self, *a, **k):
        return FakeCursor(self.state)

    async def commit(self):
        if self.state.get("crash_on_commit"):
            raise RuntimeError("db down")

    async def rollback(self):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def make_conn_factory(state):
    def factory():
        if state.get("fail"):
            raise RuntimeError("db unavailable")
        return FakeConn(state)
    return factory


class TestClaimMsgStateMachine(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.state = {"rows": {}, "archived": False, "fail": False}
        self._orig = dbchat.get_db_connection
        dbchat.get_db_connection = make_conn_factory(self.state)

    def tearDown(self):
        dbchat.get_db_connection = self._orig

    async def test_fail_closed_on_db_error(self):
        self.state["fail"] = True
        res = await dbchat.claim_msg("msg-1", "123")
        self.assertEqual(getattr(res, "status_code", 200), 503)
        body = json.loads(res.body)
        self.assertFalse(body["fresh"], "数据库异常时绝不能返回 fresh=true")
        self.assertTrue(body["retryable"])

    async def test_new_message_is_claimed_once(self):
        res = await dbchat.claim_msg("msg-1", "123")
        self.assertTrue(res["fresh"])
        self.assertEqual(res["state"], "processing")
        self.assertEqual(res["claim_token"], 1)

        again = await dbchat.claim_msg("msg-1", "123")
        self.assertFalse(again["fresh"], "租约内重复投递必须被拦截")
        self.assertEqual(again["reason"], "in_progress")

    async def test_same_msgid_different_instance_is_isolated(self):
        a = await dbchat.claim_msg("same-id", "111")
        b = await dbchat.claim_msg("same-id", "222")
        self.assertTrue(a["fresh"])
        self.assertTrue(b["fresh"], "不同实例的相同消息 ID 不能互相误判")
        self.assertIn("111:same-id", self.state["rows"])
        self.assertIn("222:same-id", self.state["rows"])

    async def test_archived_message_is_duplicate(self):
        key = "123:msg-9"
        self.state["rows"][key] = {
            "state": "received", "confirmed": 0, "attempts": 0,
            "claim_version": 0, "lease_until": None,
            "created_at": datetime.now(), "instance": "123",
        }
        self.state["archived"] = True
        res = await dbchat.claim_msg("msg-9", "123")
        self.assertFalse(res["fresh"])
        self.assertEqual(res["reason"], "already_archived")
        self.assertEqual(self.state["rows"][key]["state"], "processed")

    async def test_ten_duplicate_deliveries_claim_only_once(self):
        results = [await dbchat.claim_msg("dup-10", "1") for _ in range(10)]
        fresh = [r for r in results if r.get("fresh") is True]
        self.assertEqual(len(fresh), 1, "同一消息投递 10 次只能有 1 次 fresh")
        self.assertEqual(self.state["rows"]["1:dup-10"]["state"], "processing")

    async def test_expired_lease_is_recovered_with_fencing(self):
        key = "123:msg-old"
        self.state["rows"][key] = {
            "state": "processing", "confirmed": 0, "attempts": 1,
            "claim_version": 4, "lease_until": datetime.now() - timedelta(seconds=1),
            "created_at": datetime.now() - timedelta(minutes=10), "instance": "123",
        }
        res = await dbchat.claim_msg("msg-old", "123")
        self.assertTrue(res["fresh"], "租约过期的卡死任务必须能被接管")
        self.assertEqual(res["reason"], "recovered")
        self.assertEqual(res["claim_token"], 5)
        self.assertEqual(self.state["rows"][key]["claim_version"], 5)


# --------------------------------------------------------------------------
# 假 Redis + 离线 ACK
# --------------------------------------------------------------------------
class FakeRedis:
    def __init__(self):
        self.lists = {}
        self.kv = {}

    async def lrange(self, key, start, end):
        return list(self.lists.get(key, []))

    async def get(self, key):
        return self.kv.get(key)

    async def set(self, key, value, ex=None):
        self.kv[key] = value
        return True

    async def delete(self, key):
        return 1 if self.kv.pop(key, None) is not None else 0

    async def lrem(self, key, count, value):
        items = self.lists.get(key, [])
        removed = 0
        out = []
        for it in items:
            if it == value and (count == 0 or removed < count):
                removed += 1
                continue
            out.append(it)
        self.lists[key] = out
        return removed


class FakeRequest:
    def __init__(self, payload):
        self._payload = payload

    async def json(self):
        return self._payload


class TestOfflineAck(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.redis = FakeRedis()
        self._orig = dbchat.get_redis

        async def fake_get_redis():
            return self.redis
        dbchat.get_redis = fake_get_redis
        self.msgs = [
            json.dumps({"msg_id": "m1", "phone_number": "8613", "chat": "a"}),
            json.dumps({"msg_id": "m2", "phone_number": "8613", "chat": "b"}),
            json.dumps({"msg_id": "m3", "phone_number": "8613", "chat": "c"}),
        ]
        self.redis.lists["offline_queue:ethan.dai"] = list(self.msgs)

    def tearDown(self):
        dbchat.get_redis = self._orig

    async def test_claim_does_not_delete(self):
        res = await dbchat.get_offline_messages("ethan.dai", "dev-1", 60)
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["total"], 3)
        self.assertTrue(res["batch_id"])
        self.assertEqual(len(self.redis.lists["offline_queue:ethan.dai"]), 3,
                         "领取时不能删除消息")

    async def test_ack_deletes_only_acked(self):
        res = await dbchat.get_offline_messages("ethan.dai", "dev-1", 60)
        ack = await dbchat.ack_offline_messages(FakeRequest({
            "recipient": "ethan.dai", "batch_id": res["batch_id"],
            "msg_ids": ["m1", "m2"]}))
        self.assertEqual(ack["acked"], 3)
        left = self.redis.lists["offline_queue:ethan.dai"]
        self.assertEqual(len(left), 0)

    async def test_ack_is_idempotent(self):
        res = await dbchat.get_offline_messages("ethan.dai", "dev-1", 60)
        payload = {"recipient": "ethan.dai", "batch_id": res["batch_id"],
                   "msg_ids": ["m1", "m2", "m3"]}
        first = await dbchat.ack_offline_messages(FakeRequest(payload))
        second = await dbchat.ack_offline_messages(FakeRequest(payload))
        self.assertEqual(first["status"], "success")
        self.assertEqual(second["acked"], 0, "重复 ACK 不能报错或重复删除")

    async def test_expired_batch_falls_back_to_msg_ids(self):
        self.redis.kv.clear()  # 模拟租约已过期，batch key 不存在
        ack = await dbchat.ack_offline_messages(FakeRequest({
            "recipient": "ethan.dai", "batch_id": "gone", "msg_ids": ["m2"]}))
        self.assertEqual(ack["acked"], 1)
        left = self.redis.lists["offline_queue:ethan.dai"]
        self.assertEqual(len(left), 2)

    async def test_ack_only_removes_its_batch(self):
        """A 领取后再来的新消息，不能被 A 的 ACK 一起删掉。"""
        res = await dbchat.get_offline_messages("ethan.dai", "dev-1", 60)
        new_msg = json.dumps({"msg_id": "m4", "phone_number": "8613", "chat": "d"})
        self.redis.lists["offline_queue:ethan.dai"].append(new_msg)
        ack = await dbchat.ack_offline_messages(FakeRequest({
            "recipient": "ethan.dai", "batch_id": res["batch_id"],
            "msg_ids": ["m1", "m2", "m3"]}))
        self.assertEqual(ack["acked"], 3)
        left = self.redis.lists["offline_queue:ethan.dai"]
        self.assertEqual(left, [new_msg], "领取之后到达的新消息必须保留")

    async def test_two_consumers_ack_does_not_error(self):
        """两台设备各自领取后，任一方 ACK 都不报错；另一方靠 cursor 补齐。"""
        a = await dbchat.get_offline_messages("ethan.dai", "dev-a", 60)
        b = await dbchat.get_offline_messages("ethan.dai", "dev-b", 60)
        self.assertNotEqual(a["batch_id"], b["batch_id"], "每次领取应有独立批次")
        ack_a = await dbchat.ack_offline_messages(FakeRequest({
            "recipient": "ethan.dai", "batch_id": a["batch_id"],
            "msg_ids": ["m1", "m2", "m3"]}))
        ack_b = await dbchat.ack_offline_messages(FakeRequest({
            "recipient": "ethan.dai", "batch_id": b["batch_id"],
            "msg_ids": ["m1", "m2", "m3"]}))
        self.assertEqual(ack_a["acked"], 3)
        self.assertEqual(ack_b["status"], "success")
        self.assertEqual(ack_b["acked"], 0)
        # 设备 B 的消息由数据库 cursor 通道补齐（见 /db/messages_since）
        self.assertEqual(self.redis.lists["offline_queue:ethan.dai"], [])

    async def test_unknown_msg_id_removes_nothing(self):
        ack = await dbchat.ack_offline_messages(FakeRequest({
            "recipient": "ethan.dai", "batch_id": "", "msg_ids": ["nope"]}))
        self.assertEqual(ack["acked"], 0)
        self.assertEqual(len(self.redis.lists["offline_queue:ethan.dai"]), 3)


class TestOwnEventAndAckMapping(unittest.IsolatedAsyncioTestCase):
    async def test_from_me_never_creates_claim(self):
        res = await dbchat.claim_msg("m-1", "123", from_me=True)
        self.assertFalse(res["fresh"])
        self.assertEqual(res["reason"], "own_event")

    async def test_ack_event_never_creates_claim(self):
        res = await dbchat.claim_msg("m-2", "123", event_type="message_ack")
        self.assertFalse(res["fresh"])
        self.assertEqual(res["reason"], "own_event")

    def test_ack_status_mapping(self):
        self.assertEqual(dbchat.map_provider_ack("1"), "accepted")
        self.assertEqual(dbchat.map_provider_ack("2"), "delivered")
        self.assertEqual(dbchat.map_provider_ack("3"), "read")
        self.assertEqual(dbchat.map_provider_ack("-1"), "failed")
        self.assertEqual(dbchat.map_provider_ack("garbage"), "")


class TestReconcileGapDetection(unittest.TestCase):
    def test_middle_gap_detected_even_when_latest_exists(self):
        remote = ["m1", "m2", "m3"]
        local = ["m1", "m3"]          # 中间缺 m2
        self.assertEqual(msg_reconcile.detect_gaps(remote, local), ["m2"])

    def test_no_gap(self):
        self.assertEqual(msg_reconcile.detect_gaps(["a", "b"], ["a", "b"]), [])

    def test_same_text_different_ids_both_kept(self):
        # 正文相同的两条真实消息 ID 不同，不能被当成重复
        remote = ["id-1", "id-2"]
        self.assertEqual(msg_reconcile.detect_gaps(remote, []), ["id-1", "id-2"])

    def test_empty_inputs(self):
        self.assertEqual(msg_reconcile.detect_gaps(None, None), [])
        self.assertEqual(msg_reconcile.detect_gaps([], ["x"]), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
