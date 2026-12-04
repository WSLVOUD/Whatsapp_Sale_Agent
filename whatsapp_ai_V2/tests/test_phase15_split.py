"""Phase 15.4 / 15.5 回归：dbchat 客户画像 SQL 拆分 + client_data 纯工具外置。

全部离线：Fake 连接，不连 MySQL/Redis/HTTP。
覆盖点：
  1. 纯工具函数从 client_data 迁出后，旧包装与实现结果一致；
  2. create_new_chat 的 8 条客户画像 SQL 走独立连接、单次 commit、顺序不变；
  3. 没有可抽取信息 / 非客户消息 / URL 消息时不触发画像 SQL；
  4. 画像写入失败不影响消息入库返回；
  5. insert_sales_record 迁到 SalesRepository 后 SQL 与失败语义不变。
"""
import asyncio
import os
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(_HERE)
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

os.environ.setdefault("WHATSAPP_MAIL_SENDER_EMAIL", "test@example.com")
os.environ.setdefault("WHATSAPP_MAIL_SENDER_PASSWORD", "test-only")
os.environ.setdefault("WHATSAPP_DB_HOST", "127.0.0.1")
os.environ.setdefault("WHATSAPP_DB_PORT", "3306")
os.environ.setdefault("WHATSAPP_DB_NAME", "unused")
os.environ.setdefault("WHATSAPP_DB_USER", "unused")
os.environ.setdefault("WHATSAPP_DB_PASSWORD", "unused")

import api.dbchat as dbchat  # noqa: E402
from common_func import client_data as cd  # noqa: E402
from common_func import client_data_utils as cdu  # noqa: E402
from repositories.customer import sales_repository  # noqa: E402


# ---------------------------------------------------------------------------
# fake DB
# ---------------------------------------------------------------------------
class _Cursor:
    def __init__(self, conn):
        self.conn = conn
        self._row = None
        self.rowcount = 1
        self.lastrowid = 1

    async def execute(self, sql, args=None):
        norm = " ".join(str(sql).split())
        self.conn.sql.append((norm, args))
        if norm.startswith("SELECT user_info FROM client_infos"):
            self._row = self.conn.user_info_row
        elif norm.startswith("SELECT pushname, pushname_source FROM customers"):
            self._row = {"pushname": "Old Nick", "pushname_source": "whatsapp"}
        else:
            self._row = None
        self.rowcount = 1
        return self.rowcount

    async def fetchone(self):
        return self._row

    async def fetchall(self):
        return []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class _Conn:
    def __init__(self, user_info_row=None):
        self.sql = []
        self.commits = 0
        self.user_info_row = user_info_row

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def cursor(self, *a, **k):
        return _Cursor(self)

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        pass


def _factory(conns, user_info_row=None):
    def make():
        c = _Conn(user_info_row)
        conns.append(c)
        return c
    return make


def _sql_text(conn):
    return [s for s, _ in conn.sql]


# ---------------------------------------------------------------------------
# 1) 纯工具外置
# ---------------------------------------------------------------------------
class TestClientDataUtils(unittest.TestCase):
    def test_canonical_recipient_parity(self):
        for value in ("elian", "Ethan.Dai", "flori fan", " sam ", "", "unknown.x"):
            self.assertEqual(cd.canonical_recipient(value), cdu.canonical_recipient(value))
        self.assertEqual(cdu.canonical_recipient("Elian"), "elian.zhu")

    def test_outbound_sender_name_parity(self):
        for value in ("elian.zhu", "ethan", "sam", "", "alice.smith"):
            self.assertEqual(cd.outbound_sender_name(value), cdu.outbound_sender_name(value))
        self.assertEqual(cdu.outbound_sender_name("alice.smith"), "Alice")

    def test_timestamp_to_datetime_parity(self):
        self.assertEqual(cdu.timestamp_to_datetime(0), "1970-01-01 08:00:00")
        self.assertEqual(cd.timestamp_to_datetime(0), cdu.timestamp_to_datetime(0))
        self.assertTrue(cdu.timestamp_to_datetime("bad").startswith("转换失败"))

    def test_poll_helpers_parity(self):
        poll = {"elian", "ethan", "johnny", "flori"}
        for value in ("ethan.dai", "Elian Zhu", "Johnny", "sam", "", "jasper.xu"):
            self.assertEqual(cd._poll_base(value), cdu.poll_base(value))
            self.assertEqual(cd._is_poll_sales(value, poll), cdu.is_poll_sales(value, poll))

    def test_quote_helpers_parity(self):
        samples = [
            ("ai: http://x/y.PNG\nsecond line", ""),
            ("user: http://x/y.mp4?t=1", None),
            ("http://x/y.m4a#a", ""),
            ("http://x/doc.pdf", "doc.pdf"),
            ("", None),
        ]
        for chat, filename in samples:
            self.assertEqual(cd._quote_url(chat), cdu.quote_url(chat))
            self.assertEqual(cd._quote_media_label(chat, filename),
                             cdu.quote_media_label(chat, filename))
        self.assertEqual(cdu.quote_media_label("http://x/y.png", ""), "图片")

    def test_utils_module_has_no_db_or_network_import(self):
        source = open(cdu.__file__, encoding="utf-8").read()
        for forbidden in ("aiomysql", "get_db_connection", "httpx", "aiohttp", "redis"):
            self.assertNotIn(forbidden, source)


# ---------------------------------------------------------------------------
# 2) create_new_chat 画像 SQL
# ---------------------------------------------------------------------------
class TestNewChatProfileExtraction(unittest.TestCase):
    def _run(self, role="user", chat="My name is Alice, email alice@example.com, "
                                     "company: Acme Ltd", existing_user_info=""):
        conns = []
        row = None if existing_user_info is None else {"user_info": existing_user_info}
        with patch.object(dbchat, "get_db_connection", _factory(conns, row)):
            result = asyncio.run(dbchat.create_new_chat(
                userID="861@c.us", chat=chat, role=role, table="conversations",
                recipient="sam", msg_id="m-1"))
        return result, conns

    def test_profile_sql_uses_own_connection_single_commit(self):
        result, conns = self._run()
        self.assertEqual(result["status"], "success")

        message_conn = next(
            c for c in conns
            if any(s.startswith("INSERT INTO conversations") for s in _sql_text(c)))
        message_sql = _sql_text(message_conn)
        self.assertTrue(any(s.startswith("INSERT INTO conversations") for s in message_sql))
        self.assertFalse(any("client_infos" in s for s in message_sql))

        profile_conns = [c for c in conns
                         if any("client_infos" in s for s in _sql_text(c))]
        self.assertEqual(len(profile_conns), 1, "画像 SQL 应集中在单独一条连接")
        profile_conn = profile_conns[0]
        profile_sql = _sql_text(profile_conn)

        expected = [
            "SELECT user_info FROM client_infos",
            "UPDATE client_infos",
            "UPDATE customers SET email=",
            "SELECT pushname, pushname_source FROM customers",
            "UPDATE customers SET pushname=",
            "UPDATE sales SET pushname=",
            "UPDATE customers SET company=",
        ]
        indexes = []
        for prefix in expected:
            idx = next((i for i, s in enumerate(profile_sql) if s.startswith(prefix)), -1)
            self.assertGreaterEqual(idx, 0, f"缺少画像 SQL: {prefix}; 实际={profile_sql}")
            indexes.append(idx)
        self.assertEqual(indexes, sorted(indexes), "画像 SQL 顺序必须保持")
        self.assertEqual(profile_conn.commits, 1, "画像 SQL 必须同一连接一次 commit")

    def test_profile_insert_branch_when_client_infos_missing(self):
        result, conns = self._run(existing_user_info=None)
        self.assertEqual(result["status"], "success")
        profile_sql = next(_sql_text(c) for c in conns
                           if any("client_infos" in s for s in _sql_text(c)))
        self.assertTrue(any(s.startswith("INSERT INTO client_infos") for s in profile_sql))
        self.assertFalse(any(s.startswith("UPDATE client_infos") for s in profile_sql))

    def test_no_contact_info_skips_profile_sql(self):
        result, conns = self._run(chat="hello there")
        self.assertEqual(result["status"], "success")
        self.assertFalse(any("client_infos" in s for c in conns for s in _sql_text(c)))

    def test_ai_role_skips_profile_sql(self):
        result, conns = self._run(role="ai")
        self.assertEqual(result["status"], "success")
        self.assertFalse(any("client_infos" in s for c in conns for s in _sql_text(c)))

    def test_url_message_skips_profile_sql(self):
        result, conns = self._run(chat="https://example.com/contact")
        self.assertEqual(result["status"], "success")
        self.assertFalse(any("client_infos" in s for c in conns for s in _sql_text(c)))

    def test_profile_failure_does_not_break_message_insert(self):
        conns = []
        from repositories.messaging.message_write_repository import MessageWriteRepository

        async def boom(self, phone_number, found):
            raise RuntimeError("profile db down")

        with patch.object(MessageWriteRepository, "merge_extracted_profile", boom), \
                patch.object(dbchat, "get_db_connection", _factory(conns)):
            result = asyncio.run(dbchat.create_new_chat(
                userID="861@c.us", chat="email alice@example.com", role="user",
                table="conversations", recipient="sam", msg_id="m-2"))
        self.assertEqual(result["status"], "success")
        self.assertTrue(any(
            s.startswith("INSERT INTO conversations")
            for c in conns for s in _sql_text(c)))


# ---------------------------------------------------------------------------
# 3) insert_sales_record 迁移
# ---------------------------------------------------------------------------
class TestInsertSalesRecord(unittest.TestCase):
    def test_repository_sql_shape_and_commit(self):
        conns = []
        with patch.object(sales_repository, "get_db_connection", _factory(conns)):
            ok = asyncio.run(sales_repository.SalesRepository().insert_record(
                "861@c.us+sam", "Bob"))
        self.assertTrue(ok)
        self.assertEqual(len(conns), 1)
        sql, args = conns[0].sql[0]
        self.assertTrue(sql.startswith("INSERT INTO sales"))
        self.assertEqual(args[0], "861@c.us")
        self.assertEqual(args[1], "861@c.us+sam")
        self.assertEqual(args[3], "sam")
        self.assertEqual(args[4], "Bob")
        self.assertEqual(conns[0].commits, 1)

    def test_wrapper_delegates_and_keeps_false_on_error(self):
        calls = []

        async def fake(self, conversation_id, pushname=None):
            calls.append((conversation_id, pushname))
            return True

        with patch.object(sales_repository.SalesRepository, "insert_record", fake):
            ok = asyncio.run(cd.insert_sales_record("861@c.us+sam", "Bob"))
        self.assertTrue(ok)
        self.assertEqual(calls, [("861@c.us+sam", "Bob")])

        # 缺少 '+' 时保持原行为：返回 False，不抛异常
        ok = asyncio.run(cd.insert_sales_record("no-plus", "Bob"))
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
