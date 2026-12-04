"""Phase 13 · CRM 写操作 Repository 单元测试（离线，不连数据库）。

覆盖 update_customer / clue / business / client_infos / sales / email 的写路径：
  - SQL 文本关键片段与参数顺序；
  - commit 位置与事务边界（同一连接内多条写）；
  - 404 / ValueError 等异常传播；
  - client_data 兼容入口的委托、返回值与异常语义。
"""
import asyncio
import io
import os
import sys
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from repositories.exceptions import EntityNotFoundError
from pymysql import Error

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(os.path.dirname(_HERE))
if _V2 not in sys.path:
    sys.path.insert(0, _V2)


def _run(coro):
    return asyncio.run(coro)


class FakeCursor:
    def __init__(self, rows=None, execute_result=None, lastrowid=0):
        self.executed = []
        self._rows = list(rows or [])
        self._execute_result = execute_result
        self.lastrowid = lastrowid
        self.rowcount = 0

    async def execute(self, sql, params=None):
        self.executed.append((sql, params))
        return self._execute_result

    async def fetchone(self):
        return self._rows[0] if self._rows else None

    async def fetchall(self):
        return self._rows

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.committed = False
        self.rolled_back = False

    def cursor(self, *args, **kwargs):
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


def _patch_db(module, cursor):
    conn = FakeConnection(cursor)
    patcher = patch(f"{module}.get_db_connection", lambda: FakeCM(conn))
    return patcher, conn


class TestCustomerWriteRepository(unittest.TestCase):
    def setUp(self):
        from repositories.customer.customer_repository import CustomerRepository
        self.repo = CustomerRepository()
        self.module = "repositories.customer.customer_repository"

    def test_update_with_sales_both_updates_one_commit(self):
        cur = FakeCursor(rows=[{"phone_number": "861@c.us"}], execute_result=1)
        p, conn = _patch_db(self.module, cur)
        with p:
            _run(self.repo.update_with_sales(
                7, {"pushname": "N"}, {"user_info": "U", "project_info": "P"}))
        self.assertTrue(conn.committed)
        self.assertEqual(len(cur.executed), 3)
        self.assertIn("SELECT phone_number FROM customers WHERE id = %s",
                      cur.executed[0][0])
        self.assertEqual(cur.executed[0][1], (7,))
        self.assertIn("UPDATE customers SET pushname = %s WHERE id = %s",
                      cur.executed[1][0])
        self.assertEqual(cur.executed[1][1], ["N", 7])
        self.assertIn(
            "UPDATE sales SET time = time, user_info = %s, project_info = %s "
            "WHERE phone_number = %s", cur.executed[2][0])
        self.assertEqual(cur.executed[2][1], ["U", "P", "861@c.us"])

    def test_update_with_sales_only_customers(self):
        cur = FakeCursor(rows=[{"phone_number": "861@c.us"}], execute_result=1)
        p, conn = _patch_db(self.module, cur)
        with p:
            _run(self.repo.update_with_sales(7, {"country": "RU"}, {}))
        self.assertTrue(conn.committed)
        self.assertEqual(len(cur.executed), 2)
        self.assertIn("UPDATE customers SET country = %s WHERE id = %s",
                      cur.executed[1][0])

    def test_update_with_sales_missing_raises_404_without_commit(self):
        cur = FakeCursor(rows=[])
        p, conn = _patch_db(self.module, cur)
        with p:
            with self.assertRaises(EntityNotFoundError) as ctx:
                _run(self.repo.update_with_sales(7, {"pushname": "N"}, {}))
        self.assertEqual(ctx.exception.entity, "客户")
        self.assertFalse(conn.committed)

    def test_update_public_updated(self):
        cur = FakeCursor(execute_result=1)
        p, conn = _patch_db(self.module, cur)
        with p:
            status = _run(self.repo.update_public(3, {"company": "ACME"}))
        self.assertEqual(status, "updated")
        self.assertTrue(conn.committed)
        self.assertIn("UPDATE customers SET company = %s WHERE id = %s",
                      cur.executed[0][0])
        self.assertEqual(cur.executed[0][1], ["ACME", 3])

    def test_update_public_unchanged_checks_existence(self):
        cur = FakeCursor(rows=[{"id": 3}], execute_result=0)
        p, conn = _patch_db(self.module, cur)
        with p:
            status = _run(self.repo.update_public(3, {"company": "ACME"}))
        self.assertEqual(status, "unchanged")
        self.assertTrue(conn.committed)
        self.assertEqual(len(cur.executed), 2)
        self.assertIn("SELECT id FROM customers WHERE id = %s", cur.executed[1][0])

    def test_update_public_missing_raises_404(self):
        cur = FakeCursor(rows=[], execute_result=0)
        p, _ = _patch_db(self.module, cur)
        with p:
            with self.assertRaises(EntityNotFoundError) as ctx:
                _run(self.repo.update_public(3, {"company": "ACME"}))
        self.assertEqual(ctx.exception.entity, "公海客户")

    def test_set_emoji_sql_and_commit(self):
        cur = FakeCursor(execute_result=2)
        p, conn = _patch_db(self.module, cur)
        with p:
            affected = _run(self.repo.set_emoji("861@c.us"))
        self.assertEqual(affected, 2)
        self.assertTrue(conn.committed)
        sql, params = cur.executed[0]
        self.assertIn("INSERT INTO new_client (phone_number, business_card)", sql)
        self.assertIn("ON DUPLICATE KEY UPDATE", sql)
        self.assertIn("business_card = VALUES(business_card)", sql)
        self.assertEqual(params, ("861@c.us", "human"))

    def test_update_pushname_if_owner_updated_commits(self):
        cur = FakeCursor(rows=[{"recipient": "sam"}], execute_result=1)
        p, conn = _patch_db(self.module, cur)
        with p:
            status, owner = _run(
                self.repo.update_pushname_if_owner("861@c.us", "N", "sam"))
        self.assertEqual((status, owner), ("updated", "sam"))
        self.assertTrue(conn.committed)
        self.assertEqual(len(cur.executed), 2)
        self.assertEqual(cur.executed[1][1], ("N", "861@c.us", "sam"))
        self.assertIn("WHERE phone_number = %s AND recipient = %s",
                      cur.executed[1][0])

    def test_update_pushname_if_owner_mismatch_no_commit(self):
        cur = FakeCursor(rows=[{"recipient": "johnny"}])
        p, conn = _patch_db(self.module, cur)
        with p:
            status, owner = _run(
                self.repo.update_pushname_if_owner("861@c.us", "N", "sam"))
        self.assertEqual((status, owner), ("mismatch", "johnny"))
        self.assertFalse(conn.committed)
        self.assertEqual(len(cur.executed), 1)

    def test_update_pushname_if_owner_missing_no_commit(self):
        cur = FakeCursor(rows=[])
        p, conn = _patch_db(self.module, cur)
        with p:
            status, owner = _run(
                self.repo.update_pushname_if_owner("861@c.us", "N", "sam"))
        self.assertEqual((status, owner), ("missing", None))
        self.assertFalse(conn.committed)


class TestSalesWriteRepository(unittest.TestCase):
    def setUp(self):
        from repositories.customer.sales_repository import SalesRepository
        self.repo = SalesRepository()
        self.module = "repositories.customer.sales_repository"

    def test_update_fields_dynamic_sql_and_commit(self):
        cur = FakeCursor()
        p, conn = _patch_db(self.module, cur)
        with p:
            ok = _run(self.repo.update_fields(
                "861@c.us+sam", {"pushname": "N", "user_info": "U"}))
        self.assertTrue(ok)
        self.assertTrue(conn.committed)
        sql, params = cur.executed[0]
        self.assertEqual(
            sql, "UPDATE sales SET time = time, pushname = %s, user_info = %s "
                 "WHERE conversation_id = %s")
        self.assertEqual(params, ["N", "U", "861@c.us+sam"])

    def test_update_fields_empty_returns_false_without_db(self):
        with patch(f"{self.module}.get_db_connection") as db:
            self.assertFalse(_run(self.repo.update_fields("c1", {})))
        db.assert_not_called()

    def test_update_fields_time_raises_value_error(self):
        with patch(f"{self.module}.get_db_connection") as db:
            with self.assertRaises(ValueError):
                _run(self.repo.update_fields("c1", {"time": "2026-01-01"}))
        db.assert_not_called()


class TestLegacyClientWriteRepository(unittest.TestCase):
    def setUp(self):
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        self.repo = LegacyClientRepository()
        self.module = "repositories.customer.legacy_client_repository"

    def test_update_business_card(self):
        cur = FakeCursor(execute_result=1)
        p, conn = _patch_db(self.module, cur)
        with p:
            affected = _run(self.repo.update_business_card("861@c.us", "sam"))
        self.assertEqual(affected, 1)
        self.assertTrue(conn.committed)
        sql, params = cur.executed[0]
        self.assertIn("UPDATE client_infos", sql)
        self.assertIn("SET business_card = %s", sql)
        self.assertIn("WHERE phone_number = %s", sql)
        self.assertEqual(params, ("sam", "861@c.us"))

    def test_update_email_by_phone(self):
        cur = FakeCursor(execute_result=1)
        p, conn = _patch_db(self.module, cur)
        with p:
            affected = _run(self.repo.update_email_by_phone("861@c.us", 0))
        self.assertEqual(affected, 1)
        self.assertTrue(conn.committed)
        sql, params = cur.executed[0]
        self.assertIn("SET email = %s", sql)
        self.assertEqual(params, (0, "861@c.us"))

    def test_update_locker(self):
        cur = FakeCursor(execute_result=1)
        p, conn = _patch_db(self.module, cur)
        with p:
            affected = _run(self.repo.update_locker("861@c.us", 3))
        self.assertEqual(affected, 1)
        self.assertTrue(conn.committed)
        sql, params = cur.executed[0]
        self.assertIn("SET locker = %s", sql)
        self.assertEqual(params, (3, "861@c.us"))

    def test_delete_by_phone(self):
        cur = FakeCursor(execute_result=1)
        p, conn = _patch_db(self.module, cur)
        with p:
            affected = _run(self.repo.delete_by_phone("861@c.us"))
        self.assertEqual(affected, 1)
        self.assertTrue(conn.committed)
        sql, params = cur.executed[0]
        self.assertIn("DELETE FROM client_infos", sql)
        self.assertEqual(params, ("861@c.us",))


class TestClueWriteRepository(unittest.TestCase):
    def setUp(self):
        from repositories.clue_repository import ClueRepository
        self.repo = ClueRepository()
        self.module = "repositories.clue_repository"
        self.data = SimpleNamespace(
            customer_name="N", owner="sam", source="web", follow_up_status="new",
            product_category="LED", lead_level="A", company_name="ACME",
            country_region="RU", remark="r", email="a@acme.com", whatsapp="861")

    def test_insert_returns_lastrowid_and_commits(self):
        cur = FakeCursor(lastrowid=9)
        p, conn = _patch_db(self.module, cur)
        with p:
            new_id = _run(self.repo.insert(self.data))
        self.assertEqual(new_id, 9)
        self.assertTrue(conn.committed)
        sql, params = cur.executed[0]
        self.assertIn("INSERT INTO manage_clue", sql)
        self.assertIn("(customer_name, owner, source, follow_up_status,", sql)
        self.assertEqual(params, (
            "N", "sam", "web", "new", "LED", "A", "ACME", "RU", "r",
            "a@acme.com", "861"))

    def test_update_fields_updated(self):
        cur = FakeCursor(execute_result=1)
        p, conn = _patch_db(self.module, cur)
        with p:
            status = _run(self.repo.update_fields(4, {"owner": "sam"}))
        self.assertEqual(status, "updated")
        self.assertTrue(conn.committed)
        self.assertEqual(
            cur.executed[0][0], "UPDATE manage_clue SET owner = %s WHERE id = %s")
        self.assertEqual(cur.executed[0][1], ["sam", 4])

    def test_update_fields_unchanged_checks_existence(self):
        cur = FakeCursor(rows=[{"id": 4}], execute_result=0)
        p, _ = _patch_db(self.module, cur)
        with p:
            status = _run(self.repo.update_fields(4, {"owner": "sam"}))
        self.assertEqual(status, "unchanged")
        self.assertEqual(len(cur.executed), 2)
        self.assertIn("SELECT id FROM manage_clue WHERE id = %s", cur.executed[1][0])

    def test_update_fields_missing_raises_404(self):
        cur = FakeCursor(rows=[], execute_result=0)
        p, _ = _patch_db(self.module, cur)
        with p:
            with self.assertRaises(EntityNotFoundError) as ctx:
                _run(self.repo.update_fields(4, {"owner": "sam"}))
        self.assertEqual(ctx.exception.entity, "线索")


class TestBusinessWriteRepository(unittest.TestCase):
    def setUp(self):
        from repositories.business_repository import BusinessRepository
        self.repo = BusinessRepository()
        self.module = "repositories.business_repository"
        self.data = SimpleNamespace(
            order_name="O", company="ACME", pushname="N", type_label="t",
            recipient="sam", state="open", stage="s1", win_rate=10,
            expected_amount=100, deal_amount=0, remarks="r")

    def test_insert_returns_lastrowid_and_commits(self):
        cur = FakeCursor(lastrowid=11)
        p, conn = _patch_db(self.module, cur)
        with p:
            new_id = _run(self.repo.insert(self.data))
        self.assertEqual(new_id, 11)
        self.assertTrue(conn.committed)
        sql, params = cur.executed[0]
        self.assertIn("INSERT INTO business", sql)
        self.assertIn("(order_name, company, pushname, type_label, recipient, "
                      "state, stage,", sql)
        self.assertEqual(params, (
            "O", "ACME", "N", "t", "sam", "open", "s1", 10, 100, 0, "r"))

    def test_update_fields_returns_affected(self):
        cur = FakeCursor(execute_result=2)
        p, conn = _patch_db(self.module, cur)
        with p:
            affected = _run(self.repo.update_fields(5, {"state": "won"}))
        self.assertEqual(affected, 2)
        self.assertTrue(conn.committed)
        self.assertEqual(
            cur.executed[0][0], "UPDATE business SET state = %s WHERE id = %s")
        self.assertEqual(cur.executed[0][1], ["won", 5])

    def test_delete_returns_affected(self):
        cur = FakeCursor(execute_result=1)
        p, conn = _patch_db(self.module, cur)
        with p:
            affected = _run(self.repo.delete(5))
        self.assertEqual(affected, 1)
        self.assertTrue(conn.committed)
        self.assertEqual(
            cur.executed[0], ("DELETE FROM business WHERE id = %s", (5,)))


class TestEmailWriteRepository(unittest.TestCase):
    def test_insert_record(self):
        from repositories.email_repository import EmailRepository
        cur = FakeCursor()
        p, conn = _patch_db("repositories.email_repository", cur)
        send_time = datetime(2026, 1, 2, 3, 4, 5)
        with p:
            _run(EmailRepository().insert_record("861@c.us", "sam", send_time))
        self.assertTrue(conn.committed)
        sql, params = cur.executed[0]
        self.assertIn("INSERT INTO email_manage (phone_number, recipient, send_time)",
                      sql)
        self.assertEqual(params, ("861@c.us", "sam", send_time))

    def test_insert_record_propagates_db_error(self):
        from repositories.email_repository import EmailRepository
        with patch("repositories.email_repository.get_db_connection",
                   side_effect=Error("db down")):
            with self.assertRaises(Error):
                _run(EmailRepository().insert_record(
                    "861@c.us", "sam", datetime(2026, 1, 2, 3, 4, 5)))


class TestCompatEntrypoints(unittest.TestCase):
    def test_update_customer_delegates(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        data = SimpleNamespace(
            pushname="N", recipient="sam", country="RU", company="ACME",
            source="web", product="LED", follow_lable="hot", star_rating=4,
            remarks="r", email="a@acme.com", user_info="U", project_info="")
        with patch.object(CustomerRepository, "update_with_sales",
                          new=AsyncMock(return_value=None)) as m:
            out = _run(client_data.update_customer(7, data))
        self.assertEqual(out, {"status": "success", "message": "更新成功",
                               "updated": True})
        m.assert_awaited_once()
        args = m.await_args.args
        self.assertEqual(args[0], 7)
        self.assertEqual(args[1]["pushname"], "N")
        self.assertEqual(args[2], {"user_info": "U", "project_info": ""})

    def test_update_customer_empty_returns_early(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        data = SimpleNamespace(
            pushname=None, recipient=None, country=None, company=None,
            source=None, product=None, follow_lable=None, star_rating=None,
            remarks=None, email=None, user_info=None, project_info=None)
        with patch.object(CustomerRepository, "update_with_sales",
                          new=AsyncMock()) as m:
            out = _run(client_data.update_customer(7, data))
        self.assertEqual(out["updated"], False)
        m.assert_not_awaited()

    def test_update_customer_db_error_becomes_http_500(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        data = SimpleNamespace(
            pushname="N", recipient=None, country=None, company=None,
            source=None, product=None, follow_lable=None, star_rating=None,
            remarks=None, email=None, user_info=None, project_info=None)
        with patch.object(CustomerRepository, "update_with_sales",
                          new=AsyncMock(side_effect=Error("db down"))):
            with self.assertRaises(HTTPException) as ctx:
                _run(client_data.update_customer(7, data))
        self.assertEqual(ctx.exception.status_code, 500)

    def test_update_public_customer_delegates(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        data = SimpleNamespace(pushname="N", company=None, email=None,
                               remarks=None, return_reason=None)
        with patch.object(CustomerRepository, "update_public",
                          new=AsyncMock(return_value="updated")):
            out = _run(client_data.update_public_customer(3, data))
        self.assertEqual(out, {"status": "success", "message": "更新成功",
                               "updated": True})
        with patch.object(CustomerRepository, "update_public",
                          new=AsyncMock(return_value="unchanged")):
            out = _run(client_data.update_public_customer(3, data))
        self.assertEqual(out["message"], "没有字段发生变化")
        self.assertFalse(out["updated"])

    def test_update_customer_pushname_delegates(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        with patch.object(CustomerRepository, "update_pushname_if_owner",
                          new=AsyncMock(return_value=("updated", "sam"))) as m:
            self.assertIsNone(_run(
                client_data.update_customer_pushname("861@c.us", "N", "sam")))
        m.assert_awaited_once_with("861@c.us", "N", "sam")

    def test_update_customer_pushname_skips_non_cus(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        with patch.object(CustomerRepository, "update_pushname_if_owner",
                          new=AsyncMock()) as m:
            _run(client_data.update_customer_pushname("123@g.us", "N", "sam"))
        m.assert_not_awaited()

    def test_set_client_emoji_delegates(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        with patch.object(CustomerRepository, "set_emoji",
                          new=AsyncMock(return_value=2)):
            self.assertTrue(_run(client_data.set_client_emoji("861@c.us")))
        with patch.object(CustomerRepository, "set_emoji",
                          new=AsyncMock(return_value=0)):
            self.assertFalse(_run(client_data.set_client_emoji("861@c.us")))

    def test_set_client_emoji_error_returns_false(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        with patch.object(CustomerRepository, "set_emoji",
                          new=AsyncMock(side_effect=RuntimeError("boom"))):
            self.assertFalse(_run(client_data.set_client_emoji("861@c.us")))

    def test_insert_manage_clue_delegates(self):
        from common_func import client_data
        from repositories.clue_repository import ClueRepository
        data = SimpleNamespace()
        with patch.object(ClueRepository, "insert", new=AsyncMock(return_value=5)):
            out = _run(client_data.insert_manage_clue(data))
        self.assertEqual(out, {"status": "success", "id": 5})

    def test_insert_manage_clue_db_error_becomes_http_500(self):
        from common_func import client_data
        from repositories.clue_repository import ClueRepository
        with patch.object(ClueRepository, "insert",
                          new=AsyncMock(side_effect=Error("db down"))):
            with self.assertRaises(HTTPException) as ctx:
                _run(client_data.insert_manage_clue(SimpleNamespace()))
        self.assertEqual(ctx.exception.status_code, 500)

    def test_update_clue_delegates(self):
        from common_func import client_data
        from repositories.clue_repository import ClueRepository
        data = SimpleNamespace(customer_name="N", owner=None, source=None,
                               follow_up_status=None, product_category=None,
                               lead_level=None, company_name=None,
                               country_region=None, remark=None, email=None,
                               whatsapp=None)
        with patch.object(ClueRepository, "update_fields",
                          new=AsyncMock(return_value="updated")):
            out = _run(client_data.update_clue(4, data))
        self.assertEqual(out, {"status": "success", "message": "更新成功",
                               "updated": True})
        with patch.object(ClueRepository, "update_fields",
                          new=AsyncMock(return_value="unchanged")):
            out = _run(client_data.update_clue(4, data))
        self.assertEqual(out["message"], "没有字段发生变化")

    def test_insert_business_delegates(self):
        from common_func import client_data
        from repositories.business_repository import BusinessRepository
        with patch.object(BusinessRepository, "insert", new=AsyncMock(return_value=8)):
            out = _run(client_data.insert_business(SimpleNamespace()))
        self.assertEqual(out, {"status": "success", "id": 8})

    def test_update_business_delegates_and_404(self):
        from common_func import client_data
        from repositories.business_repository import BusinessRepository
        data = SimpleNamespace(
            order_name=None, company=None, pushname=None, type_label=None,
            recipient=None, state="won", stage=None, win_rate=None,
            expected_amount=None, deal_amount=None, remarks=None)
        with patch.object(BusinessRepository, "update_fields",
                          new=AsyncMock(return_value=1)):
            out = _run(client_data.update_business(5, data))
        self.assertEqual(out["updated"], True)
        with patch.object(BusinessRepository, "update_fields",
                          new=AsyncMock(return_value=0)):
            with self.assertRaises(HTTPException) as ctx:
                _run(client_data.update_business(5, data))
        self.assertEqual(ctx.exception.status_code, 404)

    def test_delete_business_delegates_and_404(self):
        from common_func import client_data
        from repositories.business_repository import BusinessRepository
        with patch.object(BusinessRepository, "delete", new=AsyncMock(return_value=1)):
            self.assertEqual(
                _run(client_data.delete_business(5)),
                {"status": "success", "message": "删除成功"})
        with patch.object(BusinessRepository, "delete", new=AsyncMock(return_value=0)):
            with self.assertRaises(HTTPException) as ctx:
                _run(client_data.delete_business(5))
        self.assertEqual(ctx.exception.status_code, 404)

    def test_insert_email_record_delegates(self):
        from common_func import client_data
        from repositories.email_repository import EmailRepository
        with patch.object(EmailRepository, "insert_record",
                          new=AsyncMock()) as m:
            self.assertTrue(_run(client_data.insert_email_record("861@c.us", "sam")))
        m.assert_awaited_once()
        self.assertIsInstance(m.await_args.args[2], datetime)

    def test_insert_email_record_error_returns_false(self):
        from common_func import client_data
        from repositories.email_repository import EmailRepository
        with patch.object(EmailRepository, "insert_record",
                          new=AsyncMock(side_effect=RuntimeError("boom"))):
            self.assertFalse(_run(client_data.insert_email_record("861@c.us")))

    def test_client_infos_wrappers(self):
        from common_func import client_data
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        with patch.object(LegacyClientRepository, "update_business_card",
                          new=AsyncMock(return_value=1)):
            self.assertTrue(_run(
                client_data.update_client_business_card("861@c.us", "sam")))
        with patch.object(LegacyClientRepository, "update_email_by_phone",
                          new=AsyncMock(return_value=1)):
            self.assertTrue(_run(client_data.update_client_email_by_phone("861@c.us")))
        with patch.object(LegacyClientRepository, "update_email_by_phone",
                          new=AsyncMock(return_value=0)):
            self.assertFalse(_run(client_data.update_client_email_by_phone("861@c.us")))
        with patch.object(LegacyClientRepository, "update_locker",
                          new=AsyncMock(return_value=1)):
            self.assertTrue(_run(client_data.update_client_locker("861@c.us", 1)))
        with patch.object(LegacyClientRepository, "update_locker",
                          new=AsyncMock(return_value=0)):
            self.assertFalse(_run(client_data.update_client_locker("861@c.us", 1)))

    def test_delete_client_by_phone_delegates(self):
        from common_func import client_data
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        with patch.object(LegacyClientRepository, "delete_by_phone",
                          new=AsyncMock(return_value=2)):
            ok, msg = _run(client_data.delete_client_by_phone("861@c.us"))
        self.assertTrue(ok)
        self.assertIn("2 条记录", msg)
        with patch.object(LegacyClientRepository, "delete_by_phone",
                          new=AsyncMock(return_value=0)):
            ok, msg = _run(client_data.delete_client_by_phone("861@c.us"))
        self.assertFalse(ok)
        self.assertIn("未找到", msg)

    def test_delete_client_by_phone_rejects_bad_input(self):
        from common_func import client_data
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        with patch.object(LegacyClientRepository, "delete_by_phone",
                          new=AsyncMock()) as m:
            self.assertFalse(_run(client_data.delete_client_by_phone(""))[0])
        m.assert_not_awaited()

    def test_update_sales_info_delegates(self):
        from common_func import client_data
        from repositories.customer.sales_repository import SalesRepository
        with patch.object(SalesRepository, "update_fields",
                          new=AsyncMock(return_value=True)) as m:
            self.assertTrue(_run(
                client_data.update_sales_info("861@c.us+sam", pushname="N")))
        m.assert_awaited_once_with("861@c.us+sam", {"pushname": "N"})
        with patch.object(SalesRepository, "update_fields",
                          new=AsyncMock(return_value=False)):
            self.assertFalse(_run(client_data.update_sales_info("861@c.us+sam")))

    def test_error_semantics_preserved(self):
        from common_func import client_data
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        from repositories.customer.sales_repository import SalesRepository
        with patch.object(LegacyClientRepository, "update_business_card",
                          new=AsyncMock(side_effect=Error("db down"))):
            self.assertFalse(_run(
                client_data.update_client_business_card("861@c.us", "sam")))
        with patch.object(LegacyClientRepository, "delete_by_phone",
                          new=AsyncMock(side_effect=Error("db down"))):
            ok, msg = _run(client_data.delete_client_by_phone("861@c.us"))
        self.assertFalse(ok)
        self.assertIn("数据库操作错误", msg)
        with patch.object(SalesRepository, "update_fields",
                          new=AsyncMock(side_effect=Error("db down"))):
            self.assertFalse(_run(client_data.update_sales_info("c1", pushname="N")))

    def test_update_customer_pushname_swallows_db_error(self):
        from common_func import client_data
        from repositories.customer.customer_repository import CustomerRepository
        with patch.object(CustomerRepository, "update_pushname_if_owner",
                          new=AsyncMock(side_effect=Error("db down"))):
            self.assertIsNone(_run(
                client_data.update_customer_pushname("861@c.us", "N", "sam")))


class TestNoDuplicateSql(unittest.TestCase):
    def setUp(self):
        self.src = io.open(
            os.path.join(_V2, "common_func", "client_data.py"),
            encoding="utf-8").read()

    def test_migrated_sql_removed_from_client_data(self):
        for fragment in (
            "INSERT INTO manage_clue",
            "UPDATE manage_clue SET",
            "INSERT INTO business",
            "UPDATE business SET",
            "DELETE FROM business",
            "UPDATE client_infos",
            "DELETE FROM client_infos",
            "INSERT INTO email_manage",
            "INSERT INTO new_client (phone_number, business_card)",
            "SELECT phone_number FROM customers WHERE id = %s",
            'check_sql = "SELECT recipient FROM customers WHERE phone_number = %s"',
        ):
            self.assertNotIn(fragment, self.src)

    def test_compat_entrypoints_delegate(self):
        src = io.open(
            os.path.join(_V2, "common_func", "customer_sync.py"),
            encoding="utf-8").read()
        self.assertIn("LegacyClientRepository().update_business_card", src)


if __name__ == "__main__":
    unittest.main()
