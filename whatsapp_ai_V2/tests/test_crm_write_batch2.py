"""Phase 13 · Batch 2：6001 customers / sales 展示字段写测试。

覆盖：
- 复用的 `set_post_deal_stage`（号码补 @c.us）；
- 新增：星级/标签、pushname、前端客户信息、客户资料多表写、
  感谢信、成交客户、IFP 查+建、邮件总结；
- 每个函数：SQL 关键片段、参数顺序、单次 commit、异常向上抛不 commit；
- 多表函数（update_client_info_batch2 / upsert_email_summary_batch2）
  验证同一连接、恰好一次 commit。
全部使用 FakeCursor / FakeConnection，不连数据库。
"""
import asyncio
import json
import os
import sys
import unittest
from unittest.mock import patch

from pymysql import Error

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(_HERE)
if _V2 not in sys.path:
    sys.path.insert(0, _V2)

os.environ.setdefault("WHATSAPP_DB_HOST", "127.0.0.1")
os.environ.setdefault("WHATSAPP_DB_PORT", "3306")
os.environ.setdefault("WHATSAPP_DB_NAME", "unused")
os.environ.setdefault("WHATSAPP_DB_USER", "unused")
os.environ.setdefault("WHATSAPP_DB_PASSWORD", "unused")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.crm_internal_write import crm_write_router  # noqa: E402
from repositories import crm_write_repository as repo  # noqa: E402

app = FastAPI()
app.include_router(crm_write_router)
client = TestClient(app)

_MODULE = "repositories.crm_write_repository"


def _run(coro):
    return asyncio.run(coro)


def _forbid_db(*args, **kwargs):
    raise AssertionError("该路径不应访问数据库")


class FakeCursor:
    def __init__(self, rowcounts=None, fetchone_seq=None, raise_at=None):
        self.executed = []
        self._rowcounts = list(rowcounts or [])
        self._fetchone_seq = (list(fetchone_seq)
                              if fetchone_seq is not None else None)
        self.rowcount = 0
        self._raise_at = raise_at

    async def execute(self, sql, params=None):
        self.executed.append((sql, params))
        if self._raise_at is not None and len(self.executed) == self._raise_at:
            raise Error("db down")
        if self._rowcounts:
            self.rowcount = self._rowcounts.pop(0)
        return self.rowcount

    async def fetchone(self):
        if self._fetchone_seq is not None:
            return self._fetchone_seq.pop(0) if self._fetchone_seq else None
        return None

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


def _patch(cursor):
    conn = FakeConnection(cursor)
    return patch(f"{_MODULE}.get_db_connection", lambda: FakeCM(conn)), conn


class TestNameExtractor(unittest.TestCase):
    def test_json(self):
        self.assertEqual(
            repo._extract_name_from_user_info('{"Name": " Bob "}'), "Bob")

    def test_key_value_text(self):
        self.assertEqual(
            repo._extract_name_from_user_info("Company: X\nName: Bob"),
            "Bob")

    def test_plain_name(self):
        self.assertEqual(repo._extract_name_from_user_info("Bob Smith"),
                         "Bob Smith")

    def test_rejects_email(self):
        self.assertEqual(repo._extract_name_from_user_info("a@b.com"), "")


class TestStarsWrite(unittest.TestCase):
    def test_no_fields_skips_db(self):
        with patch(f"{_MODULE}.get_db_connection", _forbid_db):
            self.assertTrue(_run(repo.update_stars_by_phone_batch2("861@c.us")))

    def test_syncs_customers_when_owner_matches(self):
        cur = FakeCursor(rowcounts=[2],
                         fetchone_seq=[{"recipient": "sam"}])
        p, conn = _patch(cur)
        with p:
            ok = _run(repo.update_stars_by_phone_batch2(
                "861@c.us", "hot", "5", "note", "sam"))
        self.assertTrue(ok)
        self.assertEqual(len(cur.executed), 3)
        sales_sql, sales_params = cur.executed[0]
        self.assertIn("UPDATE sales", sales_sql)
        self.assertIn("SET time = time, follow_lable = %s, star_rating = %s, remarks = %s",
                      sales_sql)
        self.assertIn("WHERE phone_number = %s", sales_sql)
        self.assertEqual(sales_params, ["hot", "5", "note", "861@c.us"])
        self.assertIn("SELECT recipient FROM customers", cur.executed[1][0])
        self.assertEqual(cur.executed[1][1], ("861@c.us",))
        customer_sql, customer_params = cur.executed[2]
        self.assertIn("UPDATE customers", customer_sql)
        self.assertIn("WHERE phone_number = %s AND recipient = %s", customer_sql)
        self.assertEqual(customer_params,
                         ["hot", "5", "note", "861@c.us", "sam"])
        self.assertEqual(conn.commits, 1)

    def test_skips_customers_when_owner_differs(self):
        cur = FakeCursor(rowcounts=[1],
                         fetchone_seq=[{"recipient": "other"}])
        p, conn = _patch(cur)
        with p:
            self.assertTrue(_run(repo.update_stars_by_phone_batch2(
                "861@c.us", follow_lable="hot", recipient="sam")))
        self.assertEqual(len(cur.executed), 2)
        self.assertEqual(conn.commits, 1)

    def test_no_recipient_skips_customers(self):
        cur = FakeCursor(rowcounts=[1])
        p, conn = _patch(cur)
        with p:
            self.assertTrue(_run(repo.update_stars_by_phone_batch2(
                "861@c.us", remarks="x")))
        self.assertEqual(len(cur.executed), 1)
        self.assertEqual(conn.commits, 1)

    def test_zero_affected_returns_false(self):
        cur = FakeCursor(rowcounts=[0])
        p, conn = _patch(cur)
        with p:
            self.assertFalse(_run(repo.update_stars_by_phone_batch2(
                "861@c.us", follow_lable="hot")))
        self.assertEqual(conn.commits, 1)

    def test_error_rolls_back_and_raises(self):
        cur = FakeCursor(raise_at=1)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.update_stars_by_phone_batch2(
                    "861@c.us", follow_lable="hot"))
        self.assertTrue(conn.rolled_back)
        self.assertEqual(conn.commits, 0)


class TestPushnameWrite(unittest.TestCase):
    def test_sql_and_params(self):
        cur = FakeCursor(rowcounts=[1])
        p, conn = _patch(cur)
        with p:
            self.assertTrue(_run(repo.update_pushname_by_phone_batch2(
                "861@c.us", "Bob")))
        self.assertEqual(len(cur.executed), 2)
        sql, params = cur.executed[0]
        self.assertIn("UPDATE customers", sql)
        self.assertIn("SET pushname = %s, pushname_source = 'manual'", sql)
        self.assertEqual(params, ("Bob", "861@c.us"))
        self.assertEqual(cur.executed[1][0],
                         "UPDATE sales SET pushname = %s WHERE phone_number = %s")
        self.assertEqual(cur.executed[1][1], ("Bob", "861@c.us"))
        self.assertEqual(conn.commits, 1)

    def test_zero_affected_returns_false(self):
        cur = FakeCursor(rowcounts=[0])
        p, _ = _patch(cur)
        with p:
            self.assertFalse(_run(repo.update_pushname_by_phone_batch2(
                "861@c.us", "Bob")))

    def test_error_rolls_back(self):
        cur = FakeCursor(raise_at=2)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.update_pushname_by_phone_batch2("861@c.us", "Bob"))
        self.assertTrue(conn.rolled_back)
        self.assertEqual(conn.commits, 0)


class TestCustomerFieldsBatch2(unittest.TestCase):
    def test_customers_and_sales_same_commit(self):
        cur = FakeCursor()
        p, conn = _patch(cur)
        with p:
            self.assertTrue(_run(repo.update_customer_info_batch2(
                "861@c.us", email="a@b.com", company="ACME",
                pushname="Bob", project_info='{"details":"x"}', country="US")))
        self.assertEqual(len(cur.executed), 2)
        sql, params = cur.executed[0]
        self.assertIn("UPDATE customers", sql)
        self.assertIn("email = %s", sql)
        self.assertIn("company = %s", sql)
        self.assertIn("pushname = %s", sql)
        self.assertIn("pushname_source = 'manual'", sql)
        self.assertIn("remarks = NULL", sql)
        self.assertIn("country = %s", sql)
        self.assertEqual(params, ["a@b.com", "ACME", "Bob", "US", "861@c.us"])
        self.assertEqual(
            cur.executed[1][0],
            "UPDATE sales SET time = time, project_info = %s WHERE phone_number = %s")
        self.assertEqual(cur.executed[1][1], ('{"details":"x"}', "861@c.us"))
        self.assertEqual(conn.commits, 1)

    def test_only_project_info_skips_customers(self):
        cur = FakeCursor()
        p, _ = _patch(cur)
        with p:
            self.assertTrue(_run(repo.update_customer_info_batch2(
                "861@c.us", project_info="p")))
        self.assertEqual(len(cur.executed), 1)
        self.assertIn("UPDATE sales", cur.executed[0][0])

    def test_error_rolls_back(self):
        cur = FakeCursor(raise_at=1)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.update_customer_info_batch2(
                    "861@c.us", email="a@b.com"))
        self.assertTrue(conn.rolled_back)
        self.assertEqual(conn.commits, 0)


class TestClientInfoBatch2(unittest.TestCase):
    def test_no_change_short_circuit(self):
        with patch(f"{_MODULE}.get_db_connection", _forbid_db):
            ok, reason = _run(repo.update_client_info_batch2("861@c.us"))
        self.assertTrue(ok)
        self.assertEqual(reason, "no_change")

    def test_tool_mode_writes_client_infos_and_name(self):
        cur = FakeCursor(fetchone_seq=[{"pushname": "Alice",
                                        "pushname_source": "whatsapp"}])
        p, conn = _patch(cur)
        with p:
            ok, reason = _run(repo.update_client_info_batch2(
                "861@c.us", user_info="Name: Bob", project_info='{"details":"d"}',
                country="US", tool_mode=True))
        self.assertTrue(ok)
        self.assertEqual(reason, "success")
        self.assertEqual(len(cur.executed), 4)
        sql, params = cur.executed[0]
        self.assertIn("UPDATE client_infos", sql)
        self.assertIn("SET user_info = %s, project_info = %s", sql)
        self.assertNotIn("time = time", sql)
        self.assertEqual(params, ["Name: Bob", '{"details":"d"}', "861@c.us"])
        self.assertIn("SELECT pushname, pushname_source FROM customers",
                      cur.executed[1][0])
        self.assertIn("UPDATE customers", cur.executed[2][0])
        self.assertIn("pushname_source = 'chat'", cur.executed[2][0])
        self.assertEqual(cur.executed[2][1], ("Bob", "861@c.us"))
        self.assertEqual(
            cur.executed[3][0],
            "UPDATE sales SET pushname = %s WHERE phone_number = %s")
        self.assertEqual(cur.executed[3][1], ("Bob", "861@c.us"))
        self.assertEqual(conn.commits, 1)

    def test_manual_name_not_overwritten(self):
        cur = FakeCursor(fetchone_seq=[{"pushname": "Alice",
                                        "pushname_source": "manual"}])
        p, conn = _patch(cur)
        with p:
            _run(repo.update_client_info_batch2(
                "861@c.us", user_info="Bob", tool_mode=True))
        self.assertEqual(len(cur.executed), 2)  # UPDATE client_infos + SELECT
        self.assertEqual(conn.commits, 1)

    def test_sales_country_and_name_same_commit(self):
        cur = FakeCursor(fetchone_seq=[{"pushname": "Alice",
                                        "pushname_source": ""}])
        p, conn = _patch(cur)
        with p:
            ok, _ = _run(repo.update_client_info_batch2(
                "861@c.us", user_info="Bob", project_info="p", country="US",
                tool_mode=False))
        self.assertTrue(ok)
        self.assertEqual(len(cur.executed), 5)
        sales_sql, sales_params = cur.executed[0]
        self.assertIn("UPDATE sales", sales_sql)
        self.assertIn("SET time = time, user_info = %s, project_info = %s",
                      sales_sql)
        self.assertEqual(sales_params, ["Bob", "p", "861@c.us"])
        self.assertIn("UPDATE customers SET country = %s", cur.executed[1][0])
        self.assertEqual(cur.executed[1][1], ("US", "861@c.us"))
        self.assertEqual(conn.commits, 1)

    def test_country_only_in_tool_mode_is_noop_but_success(self):
        # 原 6003 逻辑：tool_mode=True 时 country 不会写入任何表
        cur = FakeCursor()
        p, conn = _patch(cur)
        with p:
            ok, reason = _run(repo.update_client_info_batch2(
                "861@c.us", country="US", tool_mode=True))
        self.assertTrue(ok)
        self.assertEqual(reason, "success")
        self.assertEqual(len(cur.executed), 0)
        self.assertEqual(conn.commits, 1)

    def test_error_rolls_back(self):
        cur = FakeCursor(raise_at=1)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.update_client_info_batch2(
                    "861@c.us", user_info="Bob", tool_mode=True))
        self.assertTrue(conn.rolled_back)
        self.assertEqual(conn.commits, 0)


class TestThanksSent(unittest.TestCase):
    def test_adds_suffix(self):
        cur = FakeCursor()
        p, conn = _patch(cur)
        with p:
            self.assertTrue(_run(repo.mark_thanks_sent_batch2("861")))
        sql, params = cur.executed[0]
        self.assertIn("UPDATE customers SET thanks_sent_at = NOW()", sql)
        self.assertEqual(params, ("861@c.us",))
        self.assertEqual(conn.commits, 1)

    def test_keeps_existing_suffix(self):
        cur = FakeCursor()
        p, _ = _patch(cur)
        with p:
            self.assertTrue(_run(repo.mark_thanks_sent_batch2("861@c.us")))
        self.assertEqual(cur.executed[0][1], ("861@c.us",))

    def test_zero_affected_still_true(self):
        cur = FakeCursor(rowcounts=[0])
        p, _ = _patch(cur)
        with p:
            self.assertTrue(_run(repo.mark_thanks_sent_batch2("861")))

    def test_error_rolls_back(self):
        cur = FakeCursor(raise_at=1)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.mark_thanks_sent_batch2("861"))
        self.assertTrue(conn.rolled_back)
        self.assertEqual(conn.commits, 0)


class TestPostDealStageReused(unittest.TestCase):
    def test_sql_normalizes_phone(self):
        cur = FakeCursor()
        p, conn = _patch(cur)
        with p:
            self.assertTrue(_run(repo.set_post_deal_stage("861", 2)))
        sql, params = cur.executed[0]
        self.assertIn("UPDATE customers SET post_deal_stage=%s", sql)
        self.assertEqual(params, (2, "861@c.us"))
        self.assertEqual(conn.commits, 1)

    def test_existing_suffix_untouched(self):
        cur = FakeCursor()
        p, _ = _patch(cur)
        with p:
            self.assertTrue(_run(repo.set_post_deal_stage("861@c.us", 3)))
        self.assertEqual(cur.executed[0][1], (3, "861@c.us"))


class TestDealCustomer(unittest.TestCase):
    def test_existing_row_updates(self):
        cur = FakeCursor(fetchone_seq=[{"id": 1}])
        p, conn = _patch(cur)
        with p:
            self.assertTrue(_run(repo.ensure_deal_customer_batch2(
                "861@c.us", "sam", "LED-P2-123456789012345")))
        self.assertEqual(len(cur.executed), 2)
        self.assertIn("SELECT id FROM customers", cur.executed[0][0])
        sql, params = cur.executed[1]
        self.assertIn("state_follow = 3", sql)
        self.assertIn("thanks_sent_at = NULL", sql)
        self.assertEqual(params, ("sam", "LED-P2-1234567", "861@c.us"))
        self.assertEqual(conn.commits, 1)

    def test_missing_row_inserts(self):
        cur = FakeCursor(fetchone_seq=[None])
        p, conn = _patch(cur)
        with p:
            self.assertTrue(_run(repo.ensure_deal_customer_batch2(
                "861@c.us", "sam", "LED")))
        self.assertEqual(len(cur.executed), 2)
        self.assertIn("INSERT INTO customers", cur.executed[1][0])
        self.assertEqual(cur.executed[1][1], ("861@c.us", "sam", "LED"))
        self.assertEqual(conn.commits, 1)

    def test_error_rolls_back(self):
        cur = FakeCursor(raise_at=1)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.ensure_deal_customer_batch2("861@c.us", "sam", "LED"))
        self.assertTrue(conn.rolled_back)
        self.assertEqual(conn.commits, 0)


class TestIfpCustomer(unittest.TestCase):
    def test_existing_returns_exists_without_write(self):
        cur = FakeCursor(fetchone_seq=[{"id": 1, "recipient": "sam"}])
        p, conn = _patch(cur)
        with p:
            result = _run(repo.ensure_ifp_customer_batch2(
                "861@c.us", "ifp", "Name"))
        self.assertEqual(result, {"state": "exists", "phone": "861@c.us",
                                  "recipient": "sam"})
        self.assertEqual(len(cur.executed), 1)
        self.assertEqual(conn.commits, 0)

    def test_missing_inserts(self):
        cur = FakeCursor(fetchone_seq=[None])
        p, conn = _patch(cur)
        with p:
            result = _run(repo.ensure_ifp_customer_batch2(
                "861@c.us", "ifp", "Name"))
        self.assertEqual(result, {"state": "created", "phone": "861@c.us",
                                  "recipient": "ifp"})
        self.assertEqual(len(cur.executed), 2)
        self.assertIn("INSERT INTO customers", cur.executed[1][0])
        self.assertEqual(cur.executed[1][1], ("861@c.us", "ifp", "Name"))
        self.assertEqual(conn.commits, 1)

    def test_empty_pushname_becomes_none(self):
        cur = FakeCursor(fetchone_seq=[None])
        p, _ = _patch(cur)
        with p:
            _run(repo.ensure_ifp_customer_batch2("861@c.us", "ifp"))
        self.assertEqual(cur.executed[1][1], ("861@c.us", "ifp", None))

    def test_error_rolls_back(self):
        cur = FakeCursor(raise_at=1)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.ensure_ifp_customer_batch2("861@c.us", "ifp"))
        self.assertTrue(conn.rolled_back)
        self.assertEqual(conn.commits, 0)


class TestEmailSummary(unittest.TestCase):
    def test_existing_row_merges_and_updates_both_tables_one_commit(self):
        old_proj = json.dumps({"details": "old details"}, ensure_ascii=False)
        cur = FakeCursor(fetchone_seq=[{
            "id": 7, "user_info": "Name: Old", "project_info": old_proj}])
        p, conn = _patch(cur)
        data = {"details": "new requirement", "name": "Bob",
                "company": "C" * 120, "country": "U" * 30,
                "product": "P" * 20, "email": "A@B.COM", "other": "x"}
        with p:
            merged = _run(repo.upsert_email_summary_batch2(
                "861@c.us", data, from_email="From@X.COM", today="2026-11-17"))
        self.assertEqual(merged, "old details｜邮件补充：new requirement")
        self.assertEqual(len(cur.executed), 3)
        self.assertIn("SELECT id, user_info, project_info FROM client_infos",
                      cur.executed[0][0])
        update_sql, update_params = cur.executed[1]
        self.assertIn("UPDATE client_infos", update_sql)
        self.assertIn("WHERE id=%s", update_sql)
        self.assertEqual(update_params[0], "Name: Old\nName: Bob\n"
                         + "Company: " + "C" * 120 + "\nEmail: A@B.COM\n"
                         + "Country: " + "U" * 30)
        proj = json.loads(update_params[1])
        self.assertEqual(proj["details"],
                         "old details｜邮件补充：new requirement")
        self.assertEqual(proj["follow_time"], "2026-11-17")
        self.assertEqual(update_params[2], 7)

        customer_sql, customer_params = cur.executed[2]
        self.assertIn("UPDATE customers SET", customer_sql)
        self.assertIn("company=COALESCE(NULLIF(company,''), %s)", customer_sql)
        self.assertIn("country=COALESCE(NULLIF(country,''), %s)", customer_sql)
        self.assertIn("product=COALESCE(NULLIF(product,''), %s)", customer_sql)
        self.assertIn("email=COALESCE(NULLIF(email,''), %s)", customer_sql)
        self.assertEqual(customer_params,
                         ("C" * 100, "U" * 20, "P" * 15, "from@x.com",
                          "861@c.us"))
        self.assertEqual(conn.commits, 1)

    def test_missing_row_inserts(self):
        cur = FakeCursor(fetchone_seq=[None])
        p, conn = _patch(cur)
        with p:
            merged = _run(repo.upsert_email_summary_batch2(
                "861@c.us", {"details": "d"}, today="2026-11-17"))
        self.assertEqual(merged, "d")
        self.assertEqual(len(cur.executed), 2)
        self.assertIn("INSERT INTO client_infos", cur.executed[1][0])
        self.assertEqual(cur.executed[1][1][0], "861@c.us")
        self.assertEqual(json.loads(cur.executed[1][1][2])["details"], "d")
        self.assertEqual(conn.commits, 1)

    def test_duplicate_details_not_appended(self):
        old_proj = json.dumps({"details": "already there"})
        cur = FakeCursor(fetchone_seq=[{
            "id": 1, "user_info": "", "project_info": old_proj}])
        p, _ = _patch(cur)
        with p:
            merged = _run(repo.upsert_email_summary_batch2(
                "861@c.us", {"details": "there"}, today="2026-11-17"))
        self.assertEqual(merged, "already there")

    def test_empty_details_raises(self):
        with patch(f"{_MODULE}.get_db_connection", _forbid_db):
            with self.assertRaises(ValueError):
                _run(repo.upsert_email_summary_batch2("861@c.us", {}))

    def test_error_rolls_back(self):
        cur = FakeCursor(raise_at=1)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.upsert_email_summary_batch2(
                    "861@c.us", {"details": "x"}))
        self.assertTrue(conn.rolled_back)
        self.assertEqual(conn.commits, 0)


_BATCH2_ENDPOINTS = [
    ("/internal/crm/customer_stars_batch2", {"phone_number": "861@c.us"}),
    ("/internal/crm/customer_pushname_batch2",
     {"phone_number": "861@c.us", "pushname": "Bob"}),
    ("/internal/crm/customer_fields_batch2", {"phone_number": "861@c.us"}),
    ("/internal/crm/customer_info_batch2", {"phone_number": "861@c.us"}),
    ("/internal/crm/customer_thanks_sent_batch2",
     {"phone_number": "861@c.us"}),
    ("/internal/crm/deal_customer_batch2",
     {"phone_number": "861@c.us", "recipient": "sam"}),
    ("/internal/crm/ifp_customer_batch2",
     {"phone_number": "861@c.us", "recipient": "ifp"}),
    ("/internal/crm/email_summary_batch2",
     {"phone_number": "861@c.us", "data": {"details": "x"}}),
]


class TestBatch2Endpoints(unittest.TestCase):
    def setUp(self):
        os.environ.pop("CRM_INTERNAL_TOKEN", None)
        os.environ.pop("CRM_INTERNAL_TOKEN_REQUIRED", None)

    def tearDown(self):
        os.environ.pop("CRM_INTERNAL_TOKEN", None)
        os.environ.pop("CRM_INTERNAL_TOKEN_REQUIRED", None)

    def test_all_endpoints_reject_bad_token(self):
        os.environ["CRM_INTERNAL_TOKEN"] = "secret"
        for path, payload in _BATCH2_ENDPOINTS:
            with self.subTest(path=path):
                r = client.post(path, json=payload)
                self.assertEqual(r.status_code, 401, path)

    def test_all_endpoints_require_phone(self):
        for path, payload in _BATCH2_ENDPOINTS:
            with self.subTest(path=path):
                bad = dict(payload)
                bad["phone_number"] = "  "
                r = client.post(path, json=bad)
                self.assertFalse(r.json()["ok"], path)
                self.assertEqual(r.json()["reason"], "no_identity", path)

    def test_stars_passes_optional_fields(self):
        from unittest.mock import AsyncMock
        with patch.object(repo, "update_stars_by_phone_batch2",
                          AsyncMock(return_value=True)) as fn:
            r = client.post("/internal/crm/customer_stars_batch2", json={
                "phone_number": "861@c.us", "follow_lable": "hot",
                "star_rating": "5", "remarks": "n", "recipient": "sam"})
        self.assertTrue(r.json()["ok"])
        fn.assert_awaited_once_with("861@c.us", "hot", "5", "n", "sam")

    def test_customer_info_returns_reason(self):
        async def fake(*args):
            return True, "no_change"
        with patch.object(repo, "update_client_info_batch2", fake):
            r = client.post("/internal/crm/customer_info_batch2",
                            json={"phone_number": "861@c.us"})
        self.assertEqual(r.json(), {"ok": True, "reason": "no_change"})

    def test_deal_customer_passes_args(self):
        calls = []

        async def fake(*args):
            calls.append(args)
            return True
        with patch.object(repo, "ensure_deal_customer_batch2", fake):
            r = client.post("/internal/crm/deal_customer_batch2", json={
                "phone_number": "861@c.us", "recipient": "sam",
                "product": "LED"})
        self.assertTrue(r.json()["ok"])
        self.assertEqual(calls, [("861@c.us", "sam", "LED")])

    def test_ifp_customer_returns_state(self):
        async def fake(*args):
            return {"state": "created", "phone": "861@c.us",
                    "recipient": "ifp"}
        with patch.object(repo, "ensure_ifp_customer_batch2", fake):
            r = client.post("/internal/crm/ifp_customer_batch2", json={
                "phone_number": "861@c.us", "recipient": "ifp"})
        self.assertEqual(r.json()["state"], "created")
        self.assertTrue(r.json()["ok"])

    def test_email_summary_passes_data_and_returns_details(self):
        calls = []

        async def fake(*args):
            calls.append(args)
            return "merged"
        with patch.object(repo, "upsert_email_summary_batch2", fake):
            r = client.post("/internal/crm/email_summary_batch2", json={
                "phone_number": "861@c.us", "data": {"details": "x"},
                "from_email": "a@b.com", "today": "2026-11-17"})
        self.assertEqual(r.json(), {"ok": True, "details": "merged"})
        self.assertEqual(calls, [("861@c.us", {"details": "x"},
                                  "a@b.com", "2026-11-17")])

    def test_write_failure_not_silent(self):
        async def boom(*args):
            raise RuntimeError("db down")
        with patch.object(repo, "mark_thanks_sent_batch2", boom):
            r = client.post("/internal/crm/customer_thanks_sent_batch2",
                            json={"phone_number": "861@c.us"})
        self.assertFalse(r.json()["ok"])
        self.assertEqual(r.json()["reason"], "write_failed")


if __name__ == "__main__":
    unittest.main()
