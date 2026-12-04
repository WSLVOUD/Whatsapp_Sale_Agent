"""Phase 15.4 补完 · dbchat / client_data 残留迁移的离线回归测试。

覆盖本轮迁移（全部 FakeCursor / FakeConnection，不连 MySQL/Redis/HTTP）：
  1. MessageWriteRepository.delete_chat_history —— 5 条 SQL 两种分支、单连接单 commit；
  2. MessageWriteRepository.update_chat_content —— 1 条 UPDATE；
  3. LegacyClientRepository.update_email_by_id —— client_infos 1 条 UPDATE；
  4. EmailRepository.confirm_receipt —— 4 条 SQL 同一连接、一次 commit、rowcount 语义；
  5. CustomerRepository.insert_sync_userinfo —— 2 条 SQL、只有 INSERT 分支 commit；
  6. dbchat 兼容包装的返回值 / 异常语义不变，旧 SQL 已从 api/dbchat.py 删除；
  7. common_func/message_utils.py 纯函数与 dbchat 包装结果一致，且不碰 DB/网络。
"""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

from pymysql import Error

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(os.path.dirname(_HERE))
if _V2 not in sys.path:
    sys.path.insert(0, _V2)

os.environ.setdefault("WHATSAPP_MAIL_SENDER_EMAIL", "test@example.com")
os.environ.setdefault("WHATSAPP_MAIL_SENDER_PASSWORD", "test-only")
os.environ.setdefault("WHATSAPP_DB_HOST", "127.0.0.1")
os.environ.setdefault("WHATSAPP_DB_PORT", "3306")
os.environ.setdefault("WHATSAPP_DB_NAME", "unused")
os.environ.setdefault("WHATSAPP_DB_USER", "unused")
os.environ.setdefault("WHATSAPP_DB_PASSWORD", "unused")

_WRITE_MODULE = "repositories.messaging.message_write_repository"
_EMAIL_MODULE = "repositories.email_repository"
_LEGACY_MODULE = "repositories.customer.legacy_client_repository"
_CUSTOMER_MODULE = "repositories.customer.customer_repository"


def _run(coro):
    return asyncio.run(coro)


class FakeCursor:
    def __init__(self, fetchone_seq=None, rowcounts=None, fail=False):
        self.executed = []
        self._fetchone = list(fetchone_seq or [])
        self._rowcounts = list(rowcounts or [])
        self.rowcount = 0
        self.lastrowid = 0
        self._fail = fail

    async def execute(self, sql, params=None):
        if self._fail:
            raise Error("db down")
        self.executed.append((sql, params))
        if self._rowcounts:
            self.rowcount = self._rowcounts.pop(0)
        return self.rowcount

    async def fetchone(self):
        return self._fetchone.pop(0) if self._fetchone else None

    async def fetchall(self):
        return []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.commits = 0
        self.rolled_back = False

    def cursor(self, *args, **kwargs):
        return self._cursor

    async def commit(self):
        self.commits += 1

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
    conn = FakeConnection(cursor)
    return patch(f"{module}.get_db_connection", lambda: FakeCM(conn)), conn


def _sql(cursor):
    return [" ".join(str(s).split()) for s, _ in cursor.executed]


class TestDeleteChatHistory(unittest.TestCase):
    def test_phone_branch_sql_order_and_single_commit(self):
        cur = FakeCursor(fetchone_seq=[{"total": 2}, {"total": 0}],
                         rowcounts=[0, 2])
        p, conn = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            out = _run(MessageWriteRepository().delete_chat_history(
                phone_number="861@c.us"))
        self.assertEqual(out, {"table": "conversations", "total": 2,
                               "affected": 2, "remaining": 0})
        sql = _sql(cur)
        self.assertEqual(len(sql), 3, sql)
        self.assertTrue(sql[0].startswith("SELECT COUNT(*) as total FROM conversations"))
        self.assertTrue(sql[1].startswith("DELETE FROM conversations WHERE phone_number"))
        self.assertTrue(sql[2].startswith("SELECT COUNT(*) as total FROM conversations"))
        self.assertEqual(cur.executed[0][1], ("861@c.us",))
        self.assertEqual(cur.executed[1][1], ("861@c.us",))
        self.assertEqual(conn.commits, 1)

    def test_conversation_branch_targets_sales(self):
        cur = FakeCursor(fetchone_seq=[{"total": 1}, {"total": 0}],
                         rowcounts=[0, 1])
        p, conn = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            out = _run(MessageWriteRepository().delete_chat_history(
                conversation_id="861@c.us+sam"))
        self.assertEqual(out["table"], "sales")
        self.assertEqual(out["affected"], 1)
        sql = _sql(cur)
        self.assertIn("FROM sales WHERE conversation_id", sql[0])
        self.assertIn("DELETE FROM sales WHERE conversation_id", sql[1])
        self.assertEqual(conn.commits, 1)

    def test_missing_rows_returns_none_without_commit(self):
        cur = FakeCursor(fetchone_seq=[{"total": 0}])
        p, conn = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            out = _run(MessageWriteRepository().delete_chat_history(
                phone_number="861@c.us"))
        self.assertIsNone(out)
        self.assertEqual(len(cur.executed), 1)
        self.assertEqual(conn.commits, 0)

    def test_requires_exactly_one_key(self):
        cur = FakeCursor()
        p, _ = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            with self.assertRaises(ValueError):
                _run(MessageWriteRepository().delete_chat_history())
            with self.assertRaises(ValueError):
                _run(MessageWriteRepository().delete_chat_history(
                    phone_number="a", conversation_id="b"))
        self.assertEqual(cur.executed, [])

    def test_error_propagates_without_commit(self):
        cur = FakeCursor(fail=True)
        p, conn = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            with self.assertRaises(Error):
                _run(MessageWriteRepository().delete_chat_history(
                    phone_number="861@c.us"))
        self.assertEqual(conn.commits, 0)


class TestUpdateChatContent(unittest.TestCase):
    def test_sql_params_and_commit(self):
        cur = FakeCursor(rowcounts=[1])
        p, conn = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            affected = _run(MessageWriteRepository().update_chat_content(7, "hello"))
        self.assertEqual(affected, 1)
        sql, params = cur.executed[0]
        self.assertIn("UPDATE conversations", sql)
        self.assertIn("SET chat = %s", sql)
        self.assertIn("WHERE id = %s", sql)
        self.assertEqual(params, ("hello", 7))
        self.assertEqual(conn.commits, 1)

    def test_error_propagates(self):
        cur = FakeCursor(fail=True)
        p, conn = _patch(_WRITE_MODULE, cur)
        with p:
            from repositories.messaging.message_write_repository import MessageWriteRepository
            with self.assertRaises(Error):
                _run(MessageWriteRepository().update_chat_content(7, "x"))
        self.assertEqual(conn.commits, 0)


class TestUpdateClientEmailById(unittest.TestCase):
    def test_sql_params_and_commit(self):
        cur = FakeCursor(rowcounts=[1])
        p, conn = _patch(_LEGACY_MODULE, cur)
        with p:
            from repositories.customer.legacy_client_repository import LegacyClientRepository
            affected = _run(LegacyClientRepository().update_email_by_id(9, 1))
        self.assertEqual(affected, 1)
        sql, params = cur.executed[0]
        self.assertIn("UPDATE client_infos", sql)
        self.assertIn("SET email = %s", sql)
        self.assertIn("WHERE id = %s", sql)
        self.assertEqual(params, (1, 9))
        self.assertEqual(conn.commits, 1)


class TestConfirmReceipt(unittest.TestCase):
    def test_missing_record_returns_early_without_commit(self):
        cur = FakeCursor(fetchone_seq=[None])
        p, conn = _patch(_EMAIL_MODULE, cur)
        with p:
            from repositories.email_repository import EmailRepository
            out = _run(EmailRepository().confirm_receipt("861@c.us"))
        self.assertFalse(out["found"])
        self.assertIsNone(out["confirm_time"])
        self.assertEqual(len(cur.executed), 1)
        self.assertIn("FROM email_manage", cur.executed[0][0])
        self.assertEqual(conn.commits, 0)

    def test_four_sql_same_connection_single_commit(self):
        cur = FakeCursor(
            fetchone_seq=[{"recipient": "sam"}, {"business_card": None}],
            rowcounts=[0, 1, 0, 1])
        p, conn = _patch(_EMAIL_MODULE, cur)
        with p:
            from repositories.email_repository import EmailRepository
            out = _run(EmailRepository().confirm_receipt("861@c.us"))
        self.assertTrue(out["found"])
        self.assertEqual(out["recipient"], "sam")
        self.assertEqual(out["rowcount"], 1)
        self.assertIsNotNone(out["confirm_time"])
        sql = _sql(cur)
        self.assertEqual(len(sql), 4, sql)
        self.assertTrue(sql[0].startswith("SELECT recipient FROM email_manage"))
        self.assertTrue(sql[1].startswith("UPDATE email_manage SET confirm_time"))
        self.assertTrue(sql[2].startswith("SELECT business_card FROM new_client"))
        self.assertTrue(sql[3].startswith("UPDATE new_client SET business_card"))
        self.assertEqual(cur.executed[1][1], (out["confirm_time"], "861@c.us"))
        self.assertEqual(cur.executed[3][1], ("sam", "861@c.us"))
        # 4 条 SQL 必须仍在一个连接、一次 commit 内
        self.assertEqual(conn.commits, 1)

    def test_existing_business_card_keeps_rowcount_semantics(self):
        """business_card 已存在时不再 UPDATE；rowcount 仍取最后一条 SELECT（原语义）。"""
        cur = FakeCursor(
            fetchone_seq=[{"recipient": "sam"}, {"business_card": "human"}],
            rowcounts=[0, 1, 1])
        p, conn = _patch(_EMAIL_MODULE, cur)
        with p:
            from repositories.email_repository import EmailRepository
            out = _run(EmailRepository().confirm_receipt("861@c.us"))
        self.assertEqual(out["rowcount"], 1)
        self.assertEqual(len(cur.executed), 3)
        self.assertNotIn("UPDATE new_client", " ".join(_sql(cur)))
        self.assertEqual(conn.commits, 1)

    def test_error_propagates_without_commit(self):
        cur = FakeCursor(fail=True)
        p, conn = _patch(_EMAIL_MODULE, cur)
        with p:
            from repositories.email_repository import EmailRepository
            with self.assertRaises(Error):
                _run(EmailRepository().confirm_receipt("861@c.us"))
        self.assertEqual(conn.commits, 0)


class TestInsertSyncUserinfo(unittest.TestCase):
    def test_insert_branch_commits_once(self):
        cur = FakeCursor(fetchone_seq=[None], rowcounts=[1])
        p, conn = _patch(_CUSTOMER_MODULE, cur)
        with p:
            from repositories.customer.customer_repository import CustomerRepository
            status = _run(CustomerRepository().insert_sync_userinfo(
                "861@c.us", "Alice", "a@b.com", "Acme"))
        self.assertEqual(status, "inserted")
        sql = _sql(cur)
        self.assertEqual(len(sql), 2)
        self.assertTrue(sql[0].startswith(
            "SELECT id, recipient FROM customers WHERE phone_number = %s"))
        self.assertTrue(sql[1].startswith("INSERT INTO customers"))
        self.assertEqual(cur.executed[1][1],
                         ("861@c.us", "Alice", "a@b.com", "Acme", "Mike"))
        self.assertEqual(conn.commits, 1)

    def test_existing_mike_is_counted_but_not_written(self):
        cur = FakeCursor(fetchone_seq=[{"id": 1, "recipient": "Mike"}])
        p, conn = _patch(_CUSTOMER_MODULE, cur)
        with p:
            from repositories.customer.customer_repository import CustomerRepository
            status = _run(CustomerRepository().insert_sync_userinfo(
                "861@c.us", "Alice", None, None))
        self.assertEqual(status, "exists_mike")
        self.assertEqual(len(cur.executed), 1)
        self.assertEqual(conn.commits, 0)

    def test_existing_other_recipient_is_skipped(self):
        cur = FakeCursor(fetchone_seq=[{"id": 2, "recipient": "sam"}])
        p, conn = _patch(_CUSTOMER_MODULE, cur)
        with p:
            from repositories.customer.customer_repository import CustomerRepository
            status = _run(CustomerRepository().insert_sync_userinfo(
                "861@c.us", "Alice", None, None))
        self.assertEqual(status, "exists_other")
        self.assertEqual(len(cur.executed), 1)
        self.assertEqual(conn.commits, 0)


class TestDbchatWrappers(unittest.TestCase):
    def setUp(self):
        import api.dbchat as dbchat
        import api.dbchat_sync as dbchat_sync
        self.dbchat = dbchat
        self.dbchat_sync = dbchat_sync

    def test_delete_client_by_phone_success_and_error(self):
        from repositories.messaging.message_write_repository import MessageWriteRepository

        async def ok(self, *, phone_number=None, conversation_id=None):
            return {"table": "conversations", "total": 2,
                    "affected": 2, "remaining": 0}

        with patch.object(MessageWriteRepository, "delete_chat_history", ok):
            out = _run(self.dbchat.delete_client_by_phone("861@c.us"))
        self.assertTrue(out["action"])
        self.assertEqual(out["deleted_count"], 2)
        self.assertEqual(out["table"], "conversations")
        self.assertEqual(out["message"], "成功删除电话号码 861@c.us 的 2 条记录")

        async def boom(self, *, phone_number=None, conversation_id=None):
            raise Error("db down")

        with patch.object(MessageWriteRepository, "delete_chat_history", boom):
            out = _run(self.dbchat.delete_client_by_phone("861@c.us"))
        self.assertFalse(out["action"])
        self.assertIn("数据库操作错误", out["message"])

    def test_delete_client_by_phone_validation(self):
        self.assertEqual(
            _run(self.dbchat.delete_client_by_phone())["message"],
            "必须提供电话号码或会话ID")
        self.assertIn("不能同时提供", _run(self.dbchat.delete_client_by_phone(
            "861@c.us", "c1"))["message"])
        self.assertEqual(
            _run(self.dbchat.delete_client_by_phone(phone_number=861))["message"],
            "电话号码必须为字符串类型")
        self.assertEqual(
            _run(self.dbchat.delete_client_by_phone(conversation_id=1))["message"],
            "会话ID必须为字符串类型")

    def test_delete_client_by_phone_not_found_messages(self):
        from repositories.messaging.message_write_repository import MessageWriteRepository

        async def none(self, *, phone_number=None, conversation_id=None):
            return None

        with patch.object(MessageWriteRepository, "delete_chat_history", none):
            self.assertEqual(
                _run(self.dbchat.delete_client_by_phone("861@c.us"))["message"],
                "未找到电话号码 861@c.us 的记录")
            self.assertEqual(
                _run(self.dbchat.delete_client_by_phone(conversation_id="c1"))["message"],
                "未找到会话ID c1 的记录")

    def test_update_singlechat_delegates(self):
        from repositories.messaging.message_write_repository import MessageWriteRepository
        calls = []

        async def fake(self, record_id, value):
            calls.append((record_id, value))
            return 1

        with patch.object(MessageWriteRepository, "update_chat_content", fake):
            out = _run(self.dbchat.update_singlechat(7, "hi"))
        self.assertEqual(out, {"status": "success", "message": "更新成功"})
        self.assertEqual(calls, [(7, "hi")])

    def test_update_singlechat_db_error_returns_false(self):
        from repositories.messaging.message_write_repository import MessageWriteRepository

        async def boom(self, record_id, value):
            raise Error("db down")

        with patch.object(MessageWriteRepository, "update_chat_content", boom):
            self.assertFalse(_run(self.dbchat.update_singlechat(7, "hi")))

    def test_update_client_email_by_id_delegates(self):
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        calls = []

        async def fake(self, record_id, value):
            calls.append((record_id, value))
            return 1

        with patch.object(LegacyClientRepository, "update_email_by_id", fake):
            self.assertTrue(_run(self.dbchat.update_client_email_by_id(5, 1)))
        self.assertEqual(calls, [(5, 1)])

    def test_update_client_email_by_id_missing_returns_false(self):
        from repositories.customer.legacy_client_repository import LegacyClientRepository

        async def fake(self, record_id, value):
            return 0

        with patch.object(LegacyClientRepository, "update_email_by_id", fake):
            self.assertFalse(_run(self.dbchat.update_client_email_by_id(5, 1)))

    def test_confirm_email_receipt_success_info_and_error(self):
        from datetime import datetime
        from repositories.email_repository import EmailRepository
        now = datetime(2026, 1, 2, 3, 4, 5)

        async def success(self, phone_number):
            return {"found": True, "recipient": "sam",
                    "confirm_time": now, "rowcount": 1}

        with patch.object(EmailRepository, "confirm_receipt", success):
            out = _run(self.dbchat.confirm_email_receipt("861@c.us"))
        self.assertEqual(out["status"], "success")
        self.assertEqual(out["confirm_time"], "2026-01-02 03:04:05")
        self.assertEqual(out["recipient"], "sam")

        async def already(self, phone_number):
            return {"found": True, "recipient": "sam",
                    "confirm_time": now, "rowcount": 0}

        with patch.object(EmailRepository, "confirm_receipt", already):
            out = _run(self.dbchat.confirm_email_receipt("861@c.us"))
        self.assertEqual(out["status"], "info")
        self.assertIn("已被确认过", out["message"])

        async def missing(self, phone_number):
            return {"found": False, "recipient": None,
                    "confirm_time": None, "rowcount": 0}

        with patch.object(EmailRepository, "confirm_receipt", missing):
            out = _run(self.dbchat.confirm_email_receipt("861@c.us"))
        self.assertEqual(out["status"], "info")
        self.assertIn("未找到待确认", out["message"])

        async def boom(self, phone_number):
            raise RuntimeError("db down")

        with patch.object(EmailRepository, "confirm_receipt", boom):
            out = _run(self.dbchat.confirm_email_receipt("861@c.us"))
        self.assertEqual(out["status"], "error")
        self.assertIn("确认失败", out["message"])

    def test_sync_userinfo_counts(self):
        from repositories.customer.customer_repository import CustomerRepository

        rows = [
            {"phone_number": "1@c.us", "user_info": "Name: Alice, Email: a@b.com"},
            {"phone_number": "2@c.us", "user_info": "Name: Bob"},
            {"phone_number": "3@c.us", "user_info": "Name: Carol"},
            {"phone_number": "4@c.us", "user_info": "Name: Dave"},
            {"phone_number": "", "user_info": "Name: NoPhone"},
            {"phone_number": "6@c.us", "user_info": ""},
        ]
        statuses = iter(["inserted", "exists_mike", "exists_other", "inserted"])
        calls = []

        async def fake_rows():
            return rows

        async def fake_insert(self, phone, name, email, company):
            calls.append((phone, name, email, company))
            return next(statuses)

        with patch.object(self.dbchat_sync, "get_two_days_client_infos", fake_rows), \
                patch.object(CustomerRepository, "insert_sync_userinfo", fake_insert):
            out = _run(self.dbchat_sync.sync_userinfo())
        self.assertEqual(out["status"], "success")
        self.assertEqual(
            out["message"],
            "处理完成: 成功 3 条, 跳过 1 条 (recipient不是Mike), 失败 2 条")
        self.assertEqual(calls[0], ("1@c.us", "Alice", "a@b.com", None))
        self.assertEqual(calls[2], ("3@c.us", "Carol", None, None))

    def test_sync_userinfo_db_error_counts_as_failure(self):
        from repositories.customer.customer_repository import CustomerRepository

        async def fake_rows():
            return [{"phone_number": "1@c.us", "user_info": "Name: Alice"}]

        async def boom(self, phone, name, email, company):
            raise Error("db down")

        with patch.object(self.dbchat_sync, "get_two_days_client_infos", fake_rows), \
                patch.object(CustomerRepository, "insert_sync_userinfo", boom):
            out = _run(self.dbchat_sync.sync_userinfo())
        self.assertIn("成功 0 条", out["message"])
        self.assertIn("失败 1 条", out["message"])


class TestMessageUtils(unittest.TestCase):
    def test_corr_id_parity(self):
        from common_func import message_utils as mu
        from api import dbchat
        for instance, msgid in (("", ""), ("861@c.us", "m1"),
                                ("sam", "false_123_456_789@lid")):
            self.assertEqual(dbchat._corr_id(instance, msgid),
                             mu.corr_id(instance, msgid))
        self.assertEqual(len(mu.corr_id("a", "b")), 16)

    def test_group_sender_from_msgid_parity(self):
        from common_func import message_utils as mu
        from api import dbchat
        for msgid in ("false_120363_ABC_8619926823167@c.us",
                      "false_1_2_861@lid", "", "true_861@c.us"):
            self.assertEqual(dbchat._group_sender_from_msgid(msgid),
                             mu.group_sender_from_msgid(msgid))
        self.assertEqual(mu.group_sender_from_msgid("false_1_2_861@lid"), "861@lid")
        self.assertEqual(mu.group_sender_from_msgid("true_abc"), "")

    def test_offline_batch_key_parity(self):
        from common_func import message_utils as mu
        from api import dbchat
        self.assertEqual(dbchat._offline_batch_key("sam", "b1"),
                         mu.offline_batch_key("sam", "b1"))
        self.assertEqual(mu.offline_batch_key("sam", "b1"), "offline_batch:sam:b1")

    def test_map_provider_ack_parity(self):
        from common_func import message_utils as mu
        from api import dbchat
        for status in ("1", "2", "3", "-1", "sent", "delivered", "read",
                       "failed", "error", "garbage", "", None):
            self.assertEqual(dbchat.map_provider_ack(status),
                             mu.map_provider_ack(status))
        self.assertEqual(mu.map_provider_ack(" 3 "), "read")

    def test_group_sender_name(self):
        from common_func import message_utils as mu

        # 非群聊：原样返回
        self.assertEqual(
            _run(mu.group_sender_name("861@c.us", "Bob", "m1", "sam")), "Bob")
        # 群聊且没传名字：从 msgid 反查
        with patch("common_func.group_member.resolve_group_member",
                   return_value="Alice"):
            self.assertEqual(
                _run(mu.group_sender_name("123@g.us", "", "false_1_2_861@lid", "sam")),
                "Alice")
        # 群聊 + 解析失败：降级为号码前缀，不抛异常
        with patch("common_func.group_member.resolve_group_member",
                   side_effect=RuntimeError("boom")):
            self.assertEqual(
                _run(mu.group_sender_name("123@g.us", "", "false_1_2_861@lid", "sam")),
                "861")

    def test_module_has_no_db_or_network_import(self):
        from common_func import message_utils as mu
        source = open(mu.__file__, encoding="utf-8").read()
        for forbidden in ("aiomysql", "get_db_connection", "httpx",
                          "aiohttp", "redis"):
            self.assertNotIn(forbidden, source)


class TestMigratedSqlRemoved(unittest.TestCase):
    def test_dbchat_has_no_migrated_sql(self):
        src = open(os.path.join(_V2, "api", "dbchat.py"), encoding="utf-8").read()
        for fragment in ("DELETE FROM conversations",
                         "DELETE FROM sales",
                         "UPDATE conversations",
                         "UPDATE client_infos",
                         "FROM email_manage",
                         "INSERT INTO customers",
                         "SELECT id, recipient FROM customers"):
            self.assertNotIn(fragment, src, f"dbchat 仍保留已迁移 SQL: {fragment}")

    def test_sql_lives_in_repositories(self):
        write = open(os.path.join(
            _V2, "repositories", "messaging", "message_write_repository.py"),
            encoding="utf-8").read()
        self.assertIn("DELETE FROM conversations", write)
        # Phase 31：改用白名单拼接（无 f-string SQL），语义不变
        self.assertIn('"DELETE FROM " + table + " WHERE " + column + " = %s"', write)
        self.assertIn("UPDATE conversations", write)

        legacy = open(os.path.join(
            _V2, "repositories", "customer", "legacy_client_repository.py"),
            encoding="utf-8").read()
        self.assertIn("UPDATE client_infos", legacy)

        email = open(os.path.join(_V2, "repositories", "email_repository.py"),
                     encoding="utf-8").read()
        self.assertIn("UPDATE email_manage", email)
        self.assertIn("SELECT business_card", email)

        customer = open(os.path.join(
            _V2, "repositories", "customer", "customer_repository.py"),
            encoding="utf-8").read()
        customer_write = open(os.path.join(
            _V2, "repositories", "crm_customer_write_repository.py"),
            encoding="utf-8").read()
        self.assertIn("INSERT INTO customers", customer_write)
        self.assertIn("SELECT id, recipient FROM customers", customer)


if __name__ == "__main__":
    unittest.main()
