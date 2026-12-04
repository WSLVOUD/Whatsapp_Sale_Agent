"""Phase 15.3 · claim_msg / msg_seen 专项故障注入（6001，纯离线）。

只验证现有语义，不修改业务代码：
  * 空 msgid、己方回显、ACK 事件
  * processing / processed / failed / retry_wait / received 各状态
  * 租约过期接管 + claim_version fencing
  * 数据库不可用 / SQL 失败时 fail-closed
"""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import dbchat  # noqa: E402
from . import fakes      # noqa: E402

INSTANCE = "instance163251"
KEY = f"{INSTANCE}:false_1"


def _json(res):
    return json.loads(res.body)


class ClaimMsgTestBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = fakes.FakeDB()
        self._patcher = fakes.patch_connections(self.db)
        self._patcher.__enter__()

    def tearDown(self):
        self._patcher.__exit__(None, None, None)

    def seed_seen(self, *, state="received", attempts=0, version=0,
                  lease=None, confirmed=0, age_seconds=0, key=KEY):
        self.db.msg_seen[key] = {
            "msgid": key, "instance": key.split(":", 1)[0], "state": state,
            "confirmed": confirmed, "attempts": attempts,
            "claim_version": version, "lease_until": lease, "last_error": None,
            "created_at": datetime.now() - timedelta(seconds=age_seconds),
        }
        return self.db.msg_seen[key]


class TestClaimSpecialCases(ClaimMsgTestBase):
    async def test_missing_msgid_is_always_fresh_and_not_persisted(self):
        res = await dbchat.claim_msg(None, INSTANCE, event_type="message_received")
        self.assertTrue(res["fresh"])
        self.assertEqual(res["reason"], "no_msgid")
        self.assertEqual(self.db.msg_seen, {}, "空 msgid 不能创建认领记录（无幂等保护）")

    async def test_empty_string_msgid_is_also_fresh(self):
        res = await dbchat.claim_msg("", INSTANCE)
        self.assertTrue(res["fresh"])
        self.assertEqual(res["reason"], "no_msgid")

    async def test_own_event_and_ack_never_create_claim(self):
        own = await dbchat.claim_msg("false_x", INSTANCE, from_me=True)
        ack = await dbchat.claim_msg("false_y", INSTANCE, event_type="message_ack")
        reaction = await dbchat.claim_msg("false_z", INSTANCE, event_type="message_reaction")
        self.assertEqual(own["reason"], "own_event")
        self.assertEqual(ack["reason"], "own_event")
        self.assertEqual(reaction["reason"], "own_event")
        self.assertEqual(self.db.msg_seen, {})

    async def test_instance_is_part_of_key_and_stripped(self):
        a = await dbchat.claim_msg("false_1", " instanceA ")
        b = await dbchat.claim_msg("false_1", "instanceB")
        self.assertTrue(a["fresh"])
        self.assertTrue(b["fresh"])
        self.assertIn("instanceA:false_1", self.db.msg_seen)
        self.assertIn("instanceB:false_1", self.db.msg_seen)


class TestClaimStateMachine(ClaimMsgTestBase):
    async def test_processing_with_live_lease_is_in_progress(self):
        self.seed_seen(state="processing", attempts=1, version=1,
                       lease=datetime.now() + timedelta(seconds=60))
        res = await dbchat.claim_msg("false_1", INSTANCE)
        self.assertFalse(res["fresh"])
        self.assertEqual(res["reason"], "in_progress")

    async def test_expired_lease_is_recovered_with_new_token(self):
        self.seed_seen(state="processing", attempts=1, version=4,
                       lease=datetime.now() - timedelta(seconds=1))
        res = await dbchat.claim_msg("false_1", INSTANCE)
        self.assertTrue(res["fresh"])
        self.assertEqual(res["reason"], "recovered")
        self.assertEqual(res["claim_token"], 5)
        self.assertEqual(self.db.msg_seen[KEY]["claim_version"], 5)
        self.assertGreater(self.db.msg_seen[KEY]["lease_until"], datetime.now())

    async def test_processed_or_confirmed_is_duplicate(self):
        self.seed_seen(state="processed", confirmed=1, attempts=1, version=2)
        res = await dbchat.claim_msg("false_1", INSTANCE)
        self.assertFalse(res["fresh"])
        self.assertEqual(res["reason"], "duplicate")
        self.assertEqual(res["state"], "processed")

    async def test_confirmed_without_processed_is_duplicate(self):
        self.seed_seen(state="received", confirmed=1, attempts=1, version=1)
        res = await dbchat.claim_msg("false_1", INSTANCE)
        self.assertFalse(res["fresh"])
        self.assertEqual(res["reason"], "duplicate")

    async def test_failed_state_can_retry(self):
        self.seed_seen(state="failed", attempts=2, version=2,
                       lease=datetime.now() - timedelta(minutes=5))
        res = await dbchat.claim_msg("false_1", INSTANCE)
        self.assertTrue(res["fresh"])
        self.assertEqual(res["reason"], "recovered")
        self.assertEqual(res["claim_token"], 3)

    async def test_retry_wait_state_can_retry(self):
        self.seed_seen(state="retry_wait", attempts=2, version=3, lease=None)
        res = await dbchat.claim_msg("false_1", INSTANCE)
        self.assertTrue(res["fresh"])
        self.assertEqual(res["reason"], "recovered")
        self.assertEqual(self.db.msg_seen[KEY]["attempts"], 3)

    async def test_max_attempts_marks_failed_and_stops(self):
        self.seed_seen(state="failed", attempts=dbchat.CLAIM_MAX_ATTEMPTS, version=5,
                       lease=None)
        res = await dbchat.claim_msg("false_1", INSTANCE)
        self.assertFalse(res["fresh"])
        self.assertEqual(res["reason"], "max_attempts")
        self.assertEqual(res["state"], "failed")
        self.assertEqual(self.db.msg_seen[KEY]["state"], "failed")

    async def test_received_younger_than_retry_window_is_not_reclaimed(self):
        # INSERT 成功但 UPDATE 未提交时可能留下 received；默认 600s 内不再重试
        self.seed_seen(state="received", attempts=0, version=0, age_seconds=10)
        res = await dbchat.claim_msg("false_1", INSTANCE)
        self.assertFalse(res["fresh"])
        self.assertEqual(res["reason"], "duplicate")

    async def test_received_older_than_retry_window_can_be_recovered(self):
        self.seed_seen(state="received", attempts=0, version=0, age_seconds=1000)
        with patch.dict(os.environ, {"CLAIM_MSG_RETRY_MISSING_SECONDS": "600"}):
            res = await dbchat.claim_msg("false_1", INSTANCE)
        self.assertTrue(res["fresh"])
        self.assertEqual(res["reason"], "recovered")

    async def test_archive_existing_marks_processed(self):
        self.seed_seen(state="processing", attempts=1, version=1,
                       lease=datetime.now() - timedelta(seconds=1))
        self.db.archive.append({
            "id": 1, "msgid": "false_1", "phone_number": "8613@c.us",
            "instance": INSTANCE,
            "message_time": datetime.now(),
        })
        res = await dbchat.claim_msg("false_1", INSTANCE)
        self.assertFalse(res["fresh"])
        self.assertEqual(res["reason"], "already_archived")
        self.assertEqual(self.db.msg_seen[KEY]["state"], "processed")


class TestClaimFaultTolerance(ClaimMsgTestBase):
    async def test_connection_failure_is_fail_closed(self):
        self.db.fail_conn = True
        res = await dbchat.claim_msg("false_1", INSTANCE)
        self.assertEqual(getattr(res, "status_code", 200), 503)
        body = _json(res)
        self.assertFalse(body["fresh"], "无法确认状态时绝不能放行")
        self.assertTrue(body["retryable"])
        self.assertEqual(body["reason"], "db_error")

    async def test_sql_failure_after_insert_is_fail_closed(self):
        self.db.fail_sql("SELECT claim_version FROM msg_seen")
        res = await dbchat.claim_msg("false_1", INSTANCE)
        self.assertEqual(getattr(res, "status_code", 200), 503)
        self.assertFalse(_json(res)["fresh"])

    async def test_sql_failure_on_insert_keeps_no_row(self):
        self.db.fail_sql("INSERT IGNORE INTO msg_seen")
        res = await dbchat.claim_msg("false_1", INSTANCE)
        self.assertEqual(getattr(res, "status_code", 200), 503)
        self.assertEqual(self.db.msg_seen, {}, "事务回滚后不能留下半成品认领")

    async def test_claim_success_then_persistence_failure_keeps_processing(self):
        res = await dbchat.claim_msg("false_1", INSTANCE)
        self.assertTrue(res["fresh"])
        # 后续消息写入失败（模拟 legacy 入库异常），claim 不会被确认
        self.db.fail_sql("INSERT INTO chat_history_archive", times=10)
        from common_func import client_data
        from common_func.reliability import normalize_event
        norm = normalize_event(fakes.inbound_payload(msgid="false_1"))
        stored = await client_data.save_to_mysql_async(fakes.legacy_message(norm))
        self.assertIs(stored, False)
        self.assertEqual(self.db.msg_seen[KEY]["state"], "processing")
        self.assertEqual(self.db.msg_seen[KEY]["confirmed"], 0)
        self.assertEqual(self.db.archive, [])

        # 租约到期后重投可接管；成功后确认
        self.db.clear_failures()
        self.db.msg_seen[KEY]["lease_until"] = datetime.now() - timedelta(seconds=1)
        retry = await dbchat.claim_msg("false_1", INSTANCE)
        self.assertTrue(retry["fresh"])
        self.assertEqual(retry["reason"], "recovered")
        stored = await client_data.save_to_mysql_async(fakes.legacy_message(norm))
        self.assertIs(stored, True)
        await dbchat._confirm_msg_seen("false_1", INSTANCE)
        self.assertEqual(self.db.msg_seen[KEY]["state"], "processed")

    async def test_claim_lease_expiry_after_crash_allows_recovery(self):
        self.assertTrue((await dbchat.claim_msg("false_crash", INSTANCE))["fresh"])
        # 进程崩溃：没有任何后续写回，租约到期
        self.db.msg_seen[f"{INSTANCE}:false_crash"]["lease_until"] = (
            datetime.now() - timedelta(seconds=1))
        recovered = await dbchat.claim_msg("false_crash", INSTANCE)
        self.assertTrue(recovered["fresh"])
        self.assertEqual(recovered["reason"], "recovered")


if __name__ == "__main__":
    unittest.main(verbosity=2)
