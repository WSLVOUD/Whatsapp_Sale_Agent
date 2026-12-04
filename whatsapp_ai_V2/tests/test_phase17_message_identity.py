"""Phase 17 · 6001 消息身份 / archive instance / 唯一键 / durable 补偿（FakeDB）。

覆盖计划 §17.3 / §17.4 / §17.5 / §17.6 的 Python 侧行为；真实 MySQL 并发见
`tests/phase17_mysql/` 下的集成测试。
"""
import asyncio
import importlib.util as _ilu
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(_HERE)
if _V2 not in sys.path:
    sys.path.insert(0, _V2)

from api import dbchat, durable                           # noqa: E402
from common_func import client_data, durable_spool, durable_worker  # noqa: E402
from common_func.message_identity import (                # noqa: E402
    normalize_event_id, normalize_msgid, resolve_identity,
)

_spec = _ilu.spec_from_file_location(
    "phase17_6001_fakes", os.path.join(_V2, "tests", "messaging", "fakes.py"))
fakes = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(fakes)

PHONE = "8613@c.us"
RECIPIENT = "ethan.dai"
INSTANCE = "instance163251"


def _message(msgid="false_x", instance=None, recipient=RECIPIENT):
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
        "instance": instance,
    }


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self._patcher = fakes.patch_connections(self.db)
        self._patcher.__enter__()
        self._tmp = tempfile.TemporaryDirectory(prefix="p17_spool_")
        self._env = patch.dict(os.environ, {"DURABLE_SPOOL_DIR": self._tmp.name,
                                            "ARCHIVE_INSTANCE_COLUMN": "1"})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()
        self._patcher.__exit__(None, None, None)


class TestMessageIdentity(unittest.TestCase):
    def test_event_id_wins_and_is_validated(self):
        self.assertEqual(normalize_event_id(" evt-1.a:B_2 "), "evt-1.a:B_2")
        self.assertEqual(normalize_event_id("has space"), "")
        self.assertEqual(normalize_event_id("x" * 129), "")
        ident = resolve_identity(instance=INSTANCE, msgid="m1",
                                 provider_event_id="evt-1")
        self.assertEqual(ident["key"], f"evt:{INSTANCE}:evt-1")
        self.assertEqual(ident["source"], "provider_event_id")

    def test_msgid_fallback_keeps_legacy_key(self):
        ident = resolve_identity(instance=INSTANCE, msgid="false_1")
        self.assertEqual(ident["key"], f"{INSTANCE}:false_1")
        self.assertEqual(ident["source"], "msgid")

    def test_no_identity_is_explicitly_unusable(self):
        ident = resolve_identity(instance=INSTANCE, msgid=None,
                                 provider_event_id=None)
        self.assertFalse(ident["usable"])
        self.assertEqual(ident["source"], "none")
        self.assertEqual(normalize_msgid("  "), "")


class TestClaimIdentity(Base):
    async def test_event_id_dedupes_when_msgid_empty(self):
        first = await dbchat.claim_msg("", INSTANCE, provider_event_id="evt-9")
        self.assertTrue(first["fresh"])
        self.assertEqual(first["identity_source"], "provider_event_id")
        self.assertEqual(self.db.msg_seen[f"evt:{INSTANCE}:evt-9"]["state"], "processing")

        again = await dbchat.claim_msg("", INSTANCE, provider_event_id="evt-9")
        self.assertFalse(again["fresh"])
        self.assertEqual(again["reason"], "in_progress")

    async def test_same_event_id_different_instance_isolated(self):
        a = await dbchat.claim_msg("", "inst-a", provider_event_id="evt-1")
        b = await dbchat.claim_msg("", "inst-b", provider_event_id="evt-1")
        self.assertTrue(a["fresh"])
        self.assertTrue(b["fresh"])
        self.assertEqual(len(self.db.msg_seen), 2)

    async def test_invalid_event_id_falls_back_to_msgid(self):
        res = await dbchat.claim_msg("false_1", INSTANCE,
                                     provider_event_id="bad id with space")
        self.assertTrue(res["fresh"])
        self.assertEqual(res["identity_source"], "msgid")
        self.assertIn(f"{INSTANCE}:false_1", self.db.msg_seen)

    async def test_legacy_call_without_new_param_unchanged(self):
        res = await dbchat.claim_msg("false_legacy", INSTANCE)
        self.assertTrue(res["fresh"])
        self.assertEqual(res["identity_source"], "msgid")
        dup = await dbchat.claim_msg("false_legacy", INSTANCE)
        self.assertEqual(dup["reason"], "in_progress")

    async def test_no_identity_still_fresh_with_warning(self):
        res = await dbchat.claim_msg("", INSTANCE)
        self.assertTrue(res["fresh"])
        self.assertEqual(res["reason"], "no_msgid")
        self.assertEqual(res["identity_source"], "none")


class TestArchiveInstance(Base):
    def _seed_seen(self, instance, msgid="false_x"):
        key = f"{instance}:{msgid}"
        self.db.msg_seen[key] = {
            "msgid": key, "instance": instance, "state": "failed",
            "confirmed": 0, "attempts": 1, "claim_version": 2,
            "lease_until": None, "last_error": "prev",
            "created_at": datetime.now() - timedelta(seconds=5),
        }

    async def test_new_message_writes_instance(self):
        ok = await client_data.save_to_mysql_async(_message(instance=INSTANCE))
        self.assertIs(ok, True)
        self.assertEqual(self.db.archive[0]["instance"], INSTANCE)

    async def test_recovery_scoped_to_same_instance(self):
        await client_data.save_to_mysql_async(_message(instance=INSTANCE))
        self._seed_seen(INSTANCE)
        again = await dbchat.claim_msg("false_x", INSTANCE)
        self.assertFalse(again["fresh"])
        self.assertEqual(again["reason"], "already_archived")

    async def test_other_instance_not_recovered(self):
        await client_data.save_to_mysql_async(_message(instance="inst-a"))
        self._seed_seen("inst-b")
        res = await dbchat.claim_msg("false_x", "inst-b")
        self.assertTrue(res["fresh"], "不能把其他 instance 的归档当成自己已处理")

    async def test_historical_null_instance_not_guessed(self):
        await client_data.save_to_mysql_async(_message(instance=None))
        self._seed_seen(INSTANCE)
        res = await dbchat.claim_msg("false_x", INSTANCE)
        self.assertTrue(res["fresh"], "instance 为 NULL 的历史行不做猜测性恢复")

    async def test_instance_column_disabled_keeps_legacy_insert(self):
        self._env.stop()
        try:
            ok = await client_data.save_to_mysql_async(_message(instance=INSTANCE))
            self.assertIs(ok, True)
            self.assertNotIn("instance", self.db.archive[0])
        finally:
            self._env.start()


class TestArchiveUniqueConflict(Base):
    async def test_1062_is_treated_as_duplicate(self):
        self.db.archive_unique_enabled = True
        self.db.archive_skip_precheck = True  # 模拟并发：查询未命中，插入撞唯一键
        first = await client_data.save_to_mysql_async(_message(instance=INSTANCE))
        self.assertIs(first, True)
        second = await client_data.save_to_mysql_async(_message(instance=INSTANCE))
        self.assertEqual(second, "duplicate")
        self.assertEqual(len(self.db.archive), 1)


class TestDurableSpool(Base):
    def _payload(self, msgid="false_spool"):
        return fakes.inbound_payload(msgid=msgid, instance=INSTANCE)

    async def test_fallback_endpoint_persists_without_db(self):
        self.db.fail_conn = True  # durable_event 会 503
        payload = self._payload()
        res = await durable.durable_fallback(fakes.FakeRequest(payload))
        self.assertEqual(res.status_code, 202)
        body = json.loads(res.body)
        self.assertTrue(body["accepted"])
        self.assertEqual(len(durable_spool.list_rows()), 1)

    async def test_append_is_idempotent_and_claim_leases(self):
        row = durable_spool.append(self._payload(), "k1")
        self.assertEqual(row["status"], "pending")
        durable_spool.append(self._payload(), "k1")
        self.assertEqual(len(durable_spool.list_rows()), 1)

        first = durable_spool.claim("k1")
        self.assertIsNotNone(first)
        self.assertIsNone(durable_spool.claim("k1"), "租约内不能被第二个 worker 领走")

    async def test_replay_success_removes_spool_file(self):
        payload = self._payload()
        key = durable.normalize_event(payload)["event_key"]
        durable_spool.append(payload, key)
        self.assertEqual(await durable_worker.replay_spool_once(), 1)
        self.assertIsNone(durable_spool.read(key))
        self.assertEqual(len(self.db.inbox_events), 1)

    async def test_replay_failure_backoff_then_dlq_then_requeue(self):
        payload = self._payload()
        key = durable.normalize_event(payload)["event_key"]
        durable_spool.append(payload, key)
        self.db.fail_conn = True

        await durable_worker.replay_spool_once()
        row = durable_spool.read(key)
        self.assertEqual(row["attempts"], 1)
        self.assertGreater(row["next_attempt_at"], 0)
        self.db.fail_conn = False

        # 强制到点 + 连续失败到 DLQ
        with patch.object(durable_spool, "MAX_ATTEMPTS", 2):
            for _ in range(2):
                row = durable_spool.read(key)
                row["next_attempt_at"] = 0
                durable_spool._atomic_write(durable_spool._path(key), row)
                self.db.fail_conn = True
                await durable_worker.replay_spool_once()
                self.db.fail_conn = False
        self.assertEqual(durable_spool.read(key)["status"], "dlq")

        self.assertTrue(durable_spool.requeue(key))
        self.assertEqual(await durable_worker.replay_spool_once(), 1)
        self.assertIsNone(durable_spool.read(key))

    async def test_dlq_not_auto_replayed(self):
        payload = self._payload("false_dlq")
        key = durable.normalize_event(payload)["event_key"]
        durable_spool.append(payload, key)
        row = durable_spool.read(key)
        row["status"] = "dlq"
        row["attempts"] = durable_spool.MAX_ATTEMPTS
        durable_spool._atomic_write(durable_spool._path(key), row)
        self.assertEqual(await durable_worker.replay_spool_once(), 0)
        self.assertEqual(self.db.inbox_events, {})


if __name__ == "__main__":
    unittest.main()
