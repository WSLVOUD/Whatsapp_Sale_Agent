"""Phase 35 · 撤回必须落库，刷新后不能复活。"""
import asyncio
import os
import sys
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql.repositories import message_revocation_repository  # noqa: E402
from agent_runtime import media as media_runtime  # noqa: E402


class TestMarkRevoked(unittest.TestCase):
    def test_updates_archive_by_msgid_and_recipient(self):
        calls = []

        class FakeCur:
            rowcount = 1
            async def execute(self, sql, params):
                calls.append((sql, params))
            async def __aenter__(self):
                return self
            async def __aexit__(self, *a):
                return False

        class FakeConn:
            def cursor(self):
                return FakeCur()

        n = asyncio.run(message_revocation_repository.mark_revoked(
            FakeConn(), "true_abc", "sam"))
        self.assertEqual(n, 1)
        sql, params = calls[0]
        self.assertIn("SET revoked=1", sql)
        self.assertIn("WHERE msgid=%s", sql)
        self.assertEqual(params, ("true_abc", "sam"))

    def test_empty_msgid_is_noop(self):
        n = asyncio.run(message_revocation_repository.mark_revoked(object(), "", "sam"))
        self.assertEqual(n, 0)


class TestDeleteMessagePersistsRevoke(unittest.TestCase):
    def test_success_marks_archive(self):
        marked = {}

        class FakeConn:
            def close(self):
                pass

        async def fake_open():
            return FakeConn()

        async def fake_mark(conn, msg_id, recipient=""):
            marked["args"] = (msg_id, recipient)
            return 1

        account = {"instance_id": "i", "ultramsg_token": "t"}
        with mock.patch.dict(media_runtime.CASE_VIDEO_ACCOUNTS, {"sam": account}), \
                mock.patch("integrations.ultramsg_client.delete_message",
                           return_value=(True, 200, {"status": "pending"}, "")), \
                mock.patch("dbmysql.repositories.connection_helpers.open_autocommit_connection",
                           fake_open), \
                mock.patch("dbmysql.repositories.message_revocation_repository.mark_revoked",
                           fake_mark):
            out = asyncio.run(media_runtime.impl_delete_message("true_abc", "sam"))

        self.assertTrue(out["ok"])
        self.assertEqual(out["revoked_rows"], 1)
        self.assertEqual(marked["args"], ("true_abc", "sam"))


if __name__ == "__main__":
    unittest.main()
