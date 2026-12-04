"""Phase 13 · 13.4/13.5 纯查询迁移的离线测试。"""
import io
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(os.path.dirname(_HERE))
if _V2 not in sys.path:
    sys.path.insert(0, _V2)


class FakeCursor:
    def __init__(self, rows=None):
        self.executed = []
        self._rows = list(rows or [])

    async def execute(self, sql, params=None):
        self.executed.append((sql, params))

    async def fetchall(self):
        return self._rows

    async def fetchone(self):
        return self._rows[0] if self._rows else None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.rolled_back = False
        self.committed = False

    def cursor(self, *a, **k):
        return self._cursor

    async def commit(self):
        self.committed = True

    async def rollback(self):
        self.rolled_back = True


class FakeCM:
    def __init__(self, conn):
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *exc):
        return False


def _patch(module, cursor):
    return patch(f"{module}.get_db_connection", lambda: FakeCM(FakeConnection(cursor)))


class TestMessageArchiveRepository(unittest.TestCase):
    def test_returns_rows_and_uses_conversation_id(self):
        cur = FakeCursor(rows=[{"id": 1, "msgid": "m1"}])
        with _patch("repositories.messaging.message_archive_repository", cur):
            from repositories.messaging.message_archive_repository import MessageArchiveRepository
            import asyncio
            rows = asyncio.run(MessageArchiveRepository().get_chat_meta_rows("c1"))
        self.assertEqual(rows[0]["msgid"], "m1")
        sql, params = cur.executed[0]
        self.assertIn("FROM chat_history_archive", sql)
        self.assertEqual(params, ("c1",))


class TestLegacyClientRepository(unittest.TestCase):
    def test_get_client_info(self):
        cur = FakeCursor(rows=[{"id": 5, "sent_video": 1}])
        with _patch("repositories.customer.legacy_client_repository", cur):
            from repositories.customer.legacy_client_repository import LegacyClientRepository
            import asyncio
            row = asyncio.run(LegacyClientRepository().get_client_info_by_phone("861@c.us"))
        self.assertEqual(row["id"], 5)
        self.assertIn("client_infos", cur.executed[0][0])


class TestCustomerContactQuery(unittest.TestCase):
    def test_get_contact_by_phone(self):
        cur = FakeCursor(rows=[{"country": "RU", "pushname": "x"}])
        with _patch("repositories.customer.customer_repository", cur):
            from repositories.customer.customer_repository import CustomerRepository
            import asyncio
            row = asyncio.run(CustomerRepository().get_contact_by_phone("861@c.us"))
        self.assertEqual(row["country"], "RU")
        self.assertIn("country, pushname, email, company", cur.executed[0][0])


class TestCompatWrappers(unittest.TestCase):
    def test_get_country_by_phone_delegates(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        with patch.object(CustomerRepository, "get_contact_by_phone", return_value={"country": "RU"}):
            import asyncio
            self.assertEqual(asyncio.run(client_data.get_country_by_phone("861@c.us"))["country"], "RU")

    def test_get_country_by_phone_error_none(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        from pymysql import Error
        with patch.object(CustomerRepository, "get_contact_by_phone", side_effect=Error("db down")):
            import asyncio
            self.assertIsNone(asyncio.run(client_data.get_country_by_phone("861@c.us")))

    def test_get_client_by_phone_delegates(self):
        from common_func import client_data
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        with patch.object(LegacyClientRepository, "get_client_info_by_phone", return_value={"id": 1}):
            import asyncio
            self.assertEqual(asyncio.run(client_data.get_client_by_phone("861@c.us"))["id"], 1)

    def test_get_client_by_phone_error_none(self):
        from common_func import client_data
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        from pymysql import Error
        with patch.object(LegacyClientRepository, "get_client_info_by_phone",
                          side_effect=Error("db down")):
            import asyncio
            self.assertIsNone(asyncio.run(client_data.get_client_by_phone("861@c.us")))


class TestMoreQueries(unittest.TestCase):
    def test_list_with_sales(self):
        cur = FakeCursor(rows=[{"id": 1, "user_info": "u"}])
        with _patch("repositories.customer.customer_repository", cur):
            from repositories.customer.customer_repository import CustomerRepository
            import asyncio
            rows = asyncio.run(CustomerRepository().list_with_sales())
        self.assertEqual(len(rows), 1)
        self.assertIn("LEFT JOIN sales", cur.executed[0][0])

    def test_email_recipient(self):
        cur = FakeCursor(rows=[{"id": 2, "recipient": "sam"}])
        with _patch("repositories.customer.legacy_client_repository", cur):
            from repositories.customer.legacy_client_repository import LegacyClientRepository
            import asyncio
            row = asyncio.run(LegacyClientRepository().get_email_recipient_by_phone("861@c.us"))
        self.assertEqual(row["recipient"], "sam")
        self.assertIn("email_manage", cur.executed[0][0])

    def test_sales_by_conversation(self):
        cur = FakeCursor(rows=[{"pushname": "p"}])
        with _patch("repositories.customer.sales_repository", cur):
            from repositories.customer.sales_repository import SalesRepository
            import asyncio
            row = asyncio.run(SalesRepository().get_by_conversation("c1"))
        self.assertEqual(row["pushname"], "p")
        self.assertIn("FROM sales", cur.executed[0][0])

    def test_wrappers_delegate(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        from repositories.customer.sales_repository import SalesRepository
        import asyncio
        with patch.object(CustomerRepository, "list_with_sales", return_value=[{"id": 1}]):
            self.assertEqual(len(asyncio.run(client_data.customers_tables())), 1)
        with patch.object(LegacyClientRepository, "get_email_recipient_by_phone",
                          return_value={"recipient": "sam"}):
            self.assertEqual(
                asyncio.run(client_data.get_recipient_by_phone("861@c.us"))["recipient"], "sam")
        with patch.object(SalesRepository, "get_by_conversation", return_value={"pushname": "p"}):
            self.assertEqual(
                asyncio.run(client_data.get_sales_by_conversation("c1"))["pushname"], "p")

    def test_wrappers_error_returns(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        from repositories.customer.sales_repository import SalesRepository
        from pymysql import Error
        import asyncio
        with patch.object(CustomerRepository, "list_with_sales", side_effect=Error("x")):
            self.assertEqual(asyncio.run(client_data.customers_tables()), [])
        with patch.object(SalesRepository, "get_by_conversation", side_effect=Error("x")):
            self.assertIsNone(asyncio.run(client_data.get_sales_by_conversation("c1")))


class TestIdentityAndMessageRepositories(unittest.TestCase):
    def test_latest_client_info(self):
        cur = FakeCursor(rows=[{"phone_number": "861@c.us", "user_info": "u"}])
        with _patch("repositories.customer.customer_identity_repository", cur):
            from repositories.customer.customer_identity_repository import CustomerIdentityRepository
            import asyncio
            row = asyncio.run(CustomerIdentityRepository().get_latest_client_info("861@c.us"))
        self.assertEqual(row["user_info"], "u")
        self.assertIn("client_infos", cur.executed[0][0])
        self.assertIn("ORDER BY time DESC", cur.executed[0][0])

    def test_get_card(self):
        cur = FakeCursor(rows=[{"phone_number": "861@c.us", "business_card": "sam"}])
        with _patch("repositories.customer.customer_identity_repository", cur):
            from repositories.customer.customer_identity_repository import CustomerIdentityRepository
            import asyncio
            row = asyncio.run(CustomerIdentityRepository().get_card("861@c.us"))
        self.assertEqual(row["business_card"], "sam")
        self.assertIn("new_client", cur.executed[0][0])

    def test_latest_message(self):
        cur = FakeCursor(rows=[{"id": 3, "chat": "x"}])
        with _patch("repositories.messaging.message_repository", cur):
            from repositories.messaging.message_repository import MessageRepository
            import asyncio
            row = asyncio.run(MessageRepository().get_latest_message("861@c.us", "sam", "user"))
        self.assertEqual(row["id"], 3)
        self.assertIn("FROM conversations", cur.executed[0][0])
        self.assertEqual(cur.executed[0][1], ("861@c.us", "sam", "user"))

    def test_query_client_by_phone_parses_project_info(self):
        from common_func import client_data
        from repositories.customer.customer_identity_repository import CustomerIdentityRepository
        row = {"phone_number": "861@c.us", "user_info": None,
               "project_info": '[{"a": 1}, {"b": 2}]'}
        with patch.object(CustomerIdentityRepository, "get_latest_client_info", return_value=row):
            import asyncio
            out = asyncio.run(client_data.query_client_by_phone("861@c.us"))
        self.assertEqual(out["user_info"], "")
        self.assertEqual(out["project_info"], {"b": 2})

    def test_query_card_by_phone_delegates(self):
        from common_func import client_data
        from repositories.customer.customer_identity_repository import CustomerIdentityRepository
        with patch.object(CustomerIdentityRepository, "get_card",
                          return_value={"business_card": "sam"}):
            import asyncio
            self.assertEqual(
                asyncio.run(client_data.query_card_by_phone("861@c.us"))["business_card"], "sam")

    def test_identity_sql_removed(self):
        base = io.open(os.path.join(_V2, "common_func", "client_data.py"), encoding="utf-8").read()
        legacy = io.open(os.path.join(_V2, "common_func", "legacy_client_data.py"),
                         encoding="utf-8").read()
        # 改为委托：旧函数不再持有这两条 SQL
        self.assertIn("CustomerIdentityRepository().get_latest_client_info", legacy)
        self.assertIn("CustomerIdentityRepository().get_card", legacy)
        self.assertNotIn("SELECT phone_number, chat_history, user_info, project_info, time", base)
        self.assertNotIn("SELECT \n                        phone_number,\n                        business_card", base)
        dbchat = io.open(os.path.join(_V2, "api", "dbchat_manage.py"), encoding="utf-8").read()
        self.assertIn("MessageRepository().get_latest_message", dbchat)


class TestMessageHistory(unittest.TestCase):
    def test_recent_chats(self):
        cur = FakeCursor(rows=[{"chat": "a"}, {"chat": "b"}])
        with _patch("repositories.messaging.message_history_repository", cur):
            from repositories.messaging.message_history_repository import MessageHistoryRepository
            import asyncio
            rows = asyncio.run(MessageHistoryRepository().get_recent_chats("861@c.us", 30))
        self.assertEqual(len(rows), 2)
        self.assertIn("FROM conversations", cur.executed[0][0])
        self.assertEqual(cur.executed[0][1], ("861@c.us", 30))

    def test_archive_history(self):
        cur = FakeCursor(rows=[{"id": 1}])
        with _patch("repositories.messaging.message_history_repository", cur):
            from repositories.messaging.message_history_repository import MessageHistoryRepository
            import asyncio
            rows = asyncio.run(MessageHistoryRepository().get_archive_history("c1"))
        self.assertEqual(rows[0]["id"], 1)
        self.assertIn("FROM chat_history_archive", cur.executed[0][0])

    def test_dbchat_history_formats_without_time(self):
        from common_func import client_data
        from repositories.messaging.message_history_repository import MessageHistoryRepository
        rows = [{"chat": "ai: hi"}, {"chat": "user: yo"}]
        with patch.object(MessageHistoryRepository, "get_recent_chats", return_value=rows):
            import asyncio
            out = asyncio.run(client_data.dbchat_history("861@c.us"))
        self.assertEqual(out["status"], "success")
        self.assertEqual(out["data"], "ai: hi\nuser: yo")

    def test_dbchat_history_formats_with_time(self):
        from common_func import client_data
        from repositories.messaging.message_history_repository import MessageHistoryRepository
        from datetime import datetime
        rows = [{"chat": "ai: hi", "time": datetime(2026, 1, 2, 3, 4, 5)}]
        with patch.object(MessageHistoryRepository, "get_recent_chats", return_value=rows):
            import asyncio
            out = asyncio.run(client_data.dbchat_history("861@c.us", time=True))
        self.assertEqual(out["data"], "【2026-01-02 03:04:05】Mike: hi")

    def test_pull_chat_history_delegates(self):
        from common_func import client_data
        from repositories.messaging.message_history_repository import MessageHistoryRepository
        with patch.object(MessageHistoryRepository, "get_archive_history", return_value=[{"id": 1}]):
            import asyncio
            self.assertEqual(asyncio.run(client_data.pull_chat_history("c1"))[0]["id"], 1)

    def test_history_sql_removed(self):
        base = io.open(os.path.join(_V2, "common_func", "client_data.py"), encoding="utf-8").read()
        history = io.open(os.path.join(_V2, "common_func", "chat_history_data.py"),
                          encoding="utf-8").read()
        self.assertIn("MessageHistoryRepository().get_recent_chats", history)
        archive = io.open(os.path.join(_V2, "common_func", "message_history_data.py"),
                          encoding="utf-8").read()
        self.assertIn("MessageHistoryRepository().get_archive_history", archive)
        self.assertNotIn(") AS recent_chats", base)


class TestSearchArchive(unittest.TestCase):
    def test_escapes_like_wildcards(self):
        cur = FakeCursor(rows=[{"n": 0}])
        # 第一次 fetchone 返回 count，接着 fetchall 返回行；FakeCursor 两者都能给
        with _patch("repositories.messaging.message_history_repository", cur):
            from repositories.messaging.message_history_repository import MessageHistoryRepository
            import asyncio
            total, rows = asyncio.run(
                MessageHistoryRepository().search_archive("861@c.us", "sam", "50%_x", 10, 0))
        self.assertEqual(total, 0)
        # 第二条 SQL 的参数里应带转义后的 like
        sql, params = cur.executed[1]
        self.assertIn("ORDER BY message_time DESC", sql)
        self.assertEqual(params[2], "%50\\%\\_x%")

    def test_days_filter_added(self):
        cur = FakeCursor(rows=[{"n": 3}])
        with _patch("repositories.messaging.message_history_repository", cur):
            from repositories.messaging.message_history_repository import MessageHistoryRepository
            import asyncio
            asyncio.run(MessageHistoryRepository().search_archive("861@c.us", "sam", "hi", 5, 7))
        sql, params = cur.executed[0]
        self.assertIn("INTERVAL", sql)
        self.assertEqual(params[-1], 7)

    def test_route_formats_rows(self):
        from api import dbchat
        from repositories.messaging.message_history_repository import MessageHistoryRepository
        rows = [{"id": 1, "role": "user", "chat": "hello", "message_time": None,
                 "sender_name": "", "filename": ""}]
        with patch.object(MessageHistoryRepository, "search_archive",
                          return_value=(1, rows)):
            import asyncio
            out = asyncio.run(dbchat.search_chat("861@c.us", "sam", "hello"))
        self.assertEqual(out["status"], "success")
        self.assertEqual(out["messages"][0]["role_label"], "客户")


class TestPushnameAndCounts(unittest.TestCase):
    def test_exists_pushname_true(self):
        cur = FakeCursor(rows=[{"pushname": "N"}])
        with _patch("repositories.customer.sales_repository", cur):
            from repositories.customer.sales_repository import SalesRepository
            import asyncio
            self.assertTrue(asyncio.run(SalesRepository().exists_pushname("861@c.us", "sam")))

    def test_exists_pushname_empty(self):
        cur = FakeCursor(rows=[{"pushname": ""}])
        with _patch("repositories.customer.sales_repository", cur):
            from repositories.customer.sales_repository import SalesRepository
            import asyncio
            self.assertFalse(asyncio.run(SalesRepository().exists_pushname("861@c.us", "sam")))

    def test_update_pushname_pair_two_updates_and_commit(self):
        cur = FakeCursor()
        with _patch("repositories.customer.sales_repository", cur):
            from repositories.customer.sales_repository import SalesRepository
            import asyncio
            asyncio.run(SalesRepository().update_pushname_pair("861@c.us", "N", "sam"))
        self.assertEqual(len(cur.executed), 2)
        self.assertIn("UPDATE sales", cur.executed[0][0])
        self.assertIn("UPDATE customers", cur.executed[1][0])

    def test_count_user_messages_with_recipient(self):
        cur = FakeCursor(rows=[(3,)])
        with _patch("repositories.messaging.message_repository", cur):
            from repositories.messaging.message_repository import MessageRepository
            import asyncio
            n = asyncio.run(MessageRepository().count_user_messages("861@c.us", "sam"))
        self.assertEqual(n, 3)
        self.assertIn("recipient=%s", cur.executed[0][0])

    def test_count_user_messages_without_recipient(self):
        cur = FakeCursor(rows=[(0,)])
        with _patch("repositories.messaging.message_repository", cur):
            from repositories.messaging.message_repository import MessageRepository
            import asyncio
            n = asyncio.run(MessageRepository().count_user_messages("861@c.us"))
        self.assertEqual(n, 0)
        self.assertNotIn("recipient=%s", cur.executed[0][0])

    def test_recent_client_infos(self):
        cur = FakeCursor(rows=[{"id": 1}])
        with _patch("repositories.customer.legacy_client_repository", cur):
            from repositories.customer.legacy_client_repository import LegacyClientRepository
            import asyncio
            from datetime import datetime
            rows = asyncio.run(LegacyClientRepository().get_recent_client_infos(datetime(2026, 1, 1)))
        self.assertEqual(rows[0]["id"], 1)
        self.assertIn("MAX(id)", cur.executed[0][0])

    def test_wrappers(self):
        from common_func import client_data
        from repositories.customer.sales_repository import SalesRepository
        from pymysql import Error
        import asyncio
        with patch.object(SalesRepository, "exists_pushname", return_value=True):
            self.assertTrue(asyncio.run(client_data.check_pushname_exists("861@c.us", "sam")))
        with patch.object(SalesRepository, "exists_pushname", side_effect=Error("x")):
            self.assertFalse(asyncio.run(client_data.check_pushname_exists("861@c.us", "sam")))
        with patch.object(SalesRepository, "update_pushname_pair", return_value=None):
            self.assertTrue(asyncio.run(client_data.update_pushname_by_phone("861@c.us", "N", "sam")))
        with patch.object(SalesRepository, "update_pushname_pair", side_effect=Error("x")):
            self.assertFalse(asyncio.run(client_data.update_pushname_by_phone("861@c.us", "N", "sam")))

    def test_dbchat_helpers(self):
        from api import dbchat
        from repositories.messaging.message_repository import MessageRepository
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        from pymysql import Error
        import asyncio
        with patch.object(MessageRepository, "count_user_messages", return_value=4):
            out = asyncio.run(dbchat.customer_msg_count("861@c.us", "sam"))
        self.assertEqual(out["count"], 4)
        with patch.object(MessageRepository, "count_user_messages", side_effect=Error("x")):
            out = asyncio.run(dbchat.customer_msg_count("861@c.us", "sam"))
        self.assertEqual(out["count"], -1)
        with patch.object(LegacyClientRepository, "get_recent_client_infos", return_value=[{"id": 1}]):
            self.assertEqual(len(asyncio.run(dbchat.get_two_days_client_infos())), 1)


class TestCustomerQueryPage(unittest.TestCase):
    def test_query_page_builds_filters(self):
        cur = FakeCursor(rows=[{"total": 2}])
        with _patch("repositories.customer.customer_repository", cur):
            from repositories.customer.customer_repository import CustomerRepository
            import asyncio
            total, rows = asyncio.run(CustomerRepository().query_page(
                2, 10, state_follow=1, recipient="sam", search="86"))
        self.assertEqual(total, 2)
        count_sql, count_params = cur.executed[0]
        self.assertIn("COUNT(*)", count_sql)
        self.assertIn("state_follow = %s", count_sql)
        self.assertIn("customer_contacts", count_sql)
        self.assertIn("LIKE %s", count_sql)
        self.assertEqual(count_params, [1, "sam", "%86%", "%86%"])
        page_sql, page_params = cur.executed[1]
        self.assertIn("LIMIT %s OFFSET %s", page_sql)
        self.assertEqual(page_params[-2:], [10, 10])

    def test_query_page_without_filters(self):
        cur = FakeCursor(rows=[{"total": 0}])
        with _patch("repositories.customer.customer_repository", cur):
            from repositories.customer.customer_repository import CustomerRepository
            import asyncio
            total, rows = asyncio.run(CustomerRepository().query_page(1, 100))
        self.assertEqual(total, 0)
        self.assertNotIn("customer_contacts", cur.executed[0][0])

    def test_wrapper_serializes(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        row = {"id": 1, "phone_number": "861@c.us", "recipient": "sam",
               "pushname": "N", "state_follow": 1, "star_rating": 4, "time": None,
               "s.time": "2026-01-01"}
        with patch.object(CustomerRepository, "query_page", return_value=(1, [row])):
            import asyncio
            out = asyncio.run(client_data.query_customers(page=1, page_size=10))
        self.assertEqual(out["status"], "success")
        self.assertEqual(out["total_pages"], 1)
        self.assertEqual(out["data"][0].star_rating, "4")
        self.assertEqual(out["data"][0].sales_time, "2026-01-01")


class TestStateUnification(unittest.TestCase):
    def test_contact_state_wins(self):
        from common_func import client_data
        from repositories import customer_state_repository as r
        import asyncio
        with patch.object(r, "get_state_ai", return_value=1), \
                patch.object(r, "get_legacy_ai", return_value=0):
            self.assertEqual(asyncio.run(client_data.get_ai_state("861@c.us", "sam")), 1)

    def test_missing_contact_falls_back_to_legacy(self):
        """用户决策：有 recipient 但状态行缺失时回退 new_client。"""
        from common_func import client_data
        from repositories import customer_state_repository as r
        import asyncio
        with patch.object(r, "get_state_ai", return_value=None), \
                patch.object(r, "get_legacy_ai", return_value=0):
            self.assertEqual(asyncio.run(client_data.get_ai_state("861@c.us", "sam")), 0)

    def test_missing_everything_defaults_on(self):
        from common_func import client_data
        from repositories import customer_state_repository as r
        import asyncio
        with patch.object(r, "get_state_ai", return_value=None), \
                patch.object(r, "get_legacy_ai", return_value=None):
            self.assertEqual(asyncio.run(client_data.get_ai_state("861@c.us", "sam")), 1)

    def test_set_state_rejects_unlinked(self):
        from common_func import client_data
        from repositories import customer_state_repository as r
        import asyncio
        with patch.object(r, "set_contact_ai_if_linked", return_value=False):
            self.assertFalse(asyncio.run(client_data.set_ai_state("861@c.us", 0, "sam")))

    def test_set_state_single_owner_ok(self):
        from common_func import client_data
        from repositories import customer_state_repository as r
        import asyncio
        with patch.object(r, "set_contact_ai_if_linked", return_value=True), \
                patch.object(client_data, "sync_legacy_ai_state", return_value=True):
            self.assertTrue(asyncio.run(client_data.set_ai_state("861@c.us", 0, "sam")))

    def test_set_state_multiple_owners_rejected(self):
        from common_func import client_data
        from repositories import customer_state_repository as r
        import asyncio
        with patch.object(r, "set_legacy_ai_single_owner", return_value=(False, ["a", "b"])):
            self.assertFalse(asyncio.run(client_data.set_ai_state("861@c.us", 0)))


class TestIdentityDecision(unittest.TestCase):
    def test_supported_identities(self):
        from services.customer_identity_service import is_supported_customer_identity as ok
        self.assertTrue(ok("8613800000000@c.us"))
        self.assertTrue(ok("8613800000000@s.whatsapp.net"))
        self.assertTrue(ok("8613800000000"))

    def test_unsupported_identities(self):
        from services.customer_identity_service import is_supported_customer_identity as ok
        self.assertFalse(ok("123456@lid"))
        self.assertFalse(ok("120363000000@g.us"))
        self.assertFalse(ok(""))
        self.assertFalse(ok("abc"))

    def test_get_or_create_skips_lid_without_db(self):
        from common_func import client_data
        import asyncio
        self.assertIsNone(asyncio.run(client_data.get_or_create_customer("123@lid", "sam")))

    def test_sync_to_customers_skips_lid_without_db(self):
        from common_func import client_data
        import asyncio
        self.assertEqual(
            asyncio.run(client_data.sync_to_customers("123@lid", "sam", "RU")), "skipped")


class TestPublicAndEmail(unittest.TestCase):
    def test_public_page_filters(self):
        cur = FakeCursor(rows=[{"total": 1}])
        with _patch("repositories.customer.customer_repository", cur):
            from repositories.customer.customer_repository import CustomerRepository
            import asyncio
            total, rows = asyncio.run(CustomerRepository().query_public_page(
                1, 20, search="86", recipient="sam"))
        self.assertEqual(total, 1)
        sql, params = cur.executed[0]
        self.assertIn("state_follow = 4", sql)
        self.assertIn("c.recipient = %s", sql)
        self.assertEqual(params, ["sam", "%86%", "%86%"])

    def test_public_wrapper_serializes(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        row = {"id": 1, "phone_number": "861@c.us", "business_count": 2,
               "return_time": None, "return_counts": 3}
        with patch.object(CustomerRepository, "query_public_page", return_value=(1, [row])):
            import asyncio
            out = asyncio.run(client_data.query_public_customers(page=1, page_size=10))
        self.assertEqual(out["total_pages"], 1)
        self.assertEqual(out["data"][0].business_count, 2)

    def test_email_invalid(self):
        from repositories.email_repository import EmailRepository
        import asyncio
        self.assertEqual(asyncio.run(EmailRepository().find_by_email("bad")), [])

    def test_email_exact_hit_returns_first(self):
        cur = FakeCursor(rows=[{"id": 1, "direction": "sent"}])
        with _patch("repositories.email_repository", cur):
            from repositories.email_repository import EmailRepository
            import asyncio
            rows = asyncio.run(EmailRepository().find_by_email("a@acme.com"))
        self.assertEqual(rows[0]["id"], 1)
        self.assertEqual(len(cur.executed), 1)

    def test_email_public_domain_no_fallback(self):
        cur = FakeCursor(rows=[])
        with _patch("repositories.email_repository", cur):
            from repositories.email_repository import EmailRepository
            import asyncio
            rows = asyncio.run(EmailRepository().find_by_email("a@gmail.com"))
        self.assertEqual(rows, [])
        self.assertEqual(len(cur.executed), 1)


class TestClueAndBusiness(unittest.TestCase):
    def test_clue_page_with_owner(self):
        cur = FakeCursor(rows=[{"total": 2}])
        with _patch("repositories.clue_repository", cur):
            from repositories.clue_repository import ClueRepository
            import asyncio
            total, rows = asyncio.run(ClueRepository().query_page(1, 10, owner="sam"))
        self.assertEqual(total, 2)
        self.assertIn("WHERE owner = %s", cur.executed[1][0])
        self.assertEqual(cur.executed[1][1], ("sam", 10, 0))

    def test_clue_page_without_owner(self):
        cur = FakeCursor(rows=[{"total": 0}])
        with _patch("repositories.clue_repository", cur):
            from repositories.clue_repository import ClueRepository
            import asyncio
            asyncio.run(ClueRepository().query_page(1, 10))
        self.assertNotIn("WHERE owner", cur.executed[1][0])

    def test_business_page_filters(self):
        cur = FakeCursor(rows=[{"total": 1}])
        with _patch("repositories.business_repository", cur):
            from repositories.business_repository import BusinessRepository
            import asyncio
            total, rows = asyncio.run(BusinessRepository().query_page(
                1, 10, recipient="sam", state="won", search="x"))
        self.assertEqual(total, 1)
        sql, params = cur.executed[1]
        self.assertIn("recipient = %s", sql)
        self.assertIn("state = %s", sql)
        self.assertEqual(params, ["sam", "won", "%x%", "%x%", 10, 0])

    def test_wrappers_serialize(self):
        from common_func import client_data
        from repositories.clue_repository import ClueRepository
        from repositories.business_repository import BusinessRepository
        clue = {"id": 1, "customer_name": "N", "create_time": None, "owner": "sam",
                "source": "s", "follow_up_status": "new", "product_category": "LED"}
        biz = {"id": 2, "order_name": "O", "pushname": "N", "recipient": "sam",
               "create_at": None}
        import asyncio
        with patch.object(ClueRepository, "query_page", return_value=(1, [clue])):
            out = asyncio.run(client_data.query_manage_clue())
        self.assertEqual(out["data"][0].customer_name, "N")
        with patch.object(BusinessRepository, "query_page", return_value=(1, [biz])):
            out = asyncio.run(client_data.query_business())
        self.assertEqual(out["data"][0].order_name, "O")


class TestNoDuplicateSql(unittest.TestCase):
    def test_sql_removed_from_old_modules(self):
        base = io.open(os.path.join(_V2, "common_func", "client_data.py"), encoding="utf-8").read()
        self.assertNotIn("SELECT id, sent_video FROM client_infos", base)
        self.assertNotIn("SELECT country, pushname, email, company FROM customers", base)
        self.assertNotIn("SELECT id, recipient FROM email_manage", base)
        self.assertNotIn("SELECT pushname, user_info, project_info FROM sales", base)
        # customers_tables 已改为委托（query_customers 另有独立 SQL，不能按片段断言）
        legacy = io.open(os.path.join(_V2, "common_func", "legacy_client_data.py"),
                         encoding="utf-8").read()
        self.assertIn("CustomerRepository().list_with_sales", legacy)

        dbchat = io.open(os.path.join(_V2, "api", "dbchat.py"), encoding="utf-8").read()
        self.assertNotIn('"SELECT id, msgid, chat, message_time, filename, quoted_sender, quoted_text "',
                         dbchat)


if __name__ == "__main__":
    unittest.main()
