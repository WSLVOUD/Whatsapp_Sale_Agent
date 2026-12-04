"""Phase 13 · Batch 1：6001 单表写 repository + 端点契约测试。

覆盖：
- client_infos：email 置 0 / images +1 / sent_video / visitor_video / project_info；
- email_manage：image_url / order_args / insert（含 1062 视为成功）；
- new_client.business_card（读 customers.recipient，缺省 AiMark）；
- 每个写函数：SQL 关键片段、参数顺序、单次 commit、异常向上抛不 commit；
- 新增端点的鉴权失败路径（401）与失败分型。
全部使用 FakeCursor / FakeConnection，不连数据库。
"""
import asyncio
import os
import sys
import unittest
from datetime import datetime
from unittest.mock import AsyncMock, patch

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


class FakeCursor:
    def __init__(self, rowcounts=None, fetchone_seq=None, raise_on_execute=False):
        self.executed = []
        self._rowcounts = list(rowcounts or [])
        self._fetchone_seq = list(fetchone_seq) if fetchone_seq is not None else None
        self.rowcount = 0
        self._raise = raise_on_execute

    async def execute(self, sql, params=None):
        self.executed.append((sql, params))
        if self._raise:
            raise Error("db down")
        if self._rowcounts:
            self.rowcount = self._rowcounts.pop(0)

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


class TestClientInfosWrites(unittest.TestCase):
    def test_email_sets_zero(self):
        cur = FakeCursor(rowcounts=[1])
        p, conn = _patch(cur)
        with p:
            ok = _run(repo.update_client_email_by_phone("861@c.us"))
        self.assertTrue(ok)
        sql, params = cur.executed[0]
        self.assertIn("UPDATE client_infos", sql)
        self.assertIn("SET email = %s", sql)
        self.assertIn("WHERE phone_number = %s", sql)
        self.assertEqual(params, (0, "861@c.us"))
        self.assertEqual(conn.commits, 1)

    def test_email_no_row_returns_false(self):
        cur = FakeCursor(rowcounts=[0])
        p, conn = _patch(cur)
        with p:
            self.assertFalse(_run(repo.update_client_email_by_phone("861@c.us")))
        self.assertEqual(len(cur.executed), 1)
        self.assertEqual(conn.commits, 1)

    def test_images_increment(self):
        cur = FakeCursor(rowcounts=[1])
        p, conn = _patch(cur)
        with p:
            ok = _run(repo.update_client_images_by_phone("861@c.us"))
        self.assertTrue(ok)
        sql, params = cur.executed[0]
        self.assertIn("SET images = images + 1", sql)
        self.assertIn("UPDATE client_infos", sql)
        self.assertEqual(params, ("861@c.us",))
        self.assertEqual(conn.commits, 1)

    def test_images_no_row_returns_false(self):
        cur = FakeCursor(rowcounts=[0])
        p, _ = _patch(cur)
        with p:
            self.assertFalse(_run(repo.update_client_images_by_phone("861@c.us")))

    def test_sent_video(self):
        cur = FakeCursor(rowcounts=[1])
        p, conn = _patch(cur)
        with p:
            ok = _run(repo.update_client_sent_video("861@c.us", 1))
        self.assertTrue(ok)
        sql, params = cur.executed[0]
        self.assertIn("SET sent_video = %s", sql)
        self.assertEqual(params, (1, "861@c.us"))
        self.assertEqual(conn.commits, 1)

    def test_sent_video_failure(self):
        cur = FakeCursor(rowcounts=[0])
        p, _ = _patch(cur)
        with p:
            self.assertFalse(_run(repo.update_client_sent_video("861@c.us", 0)))

    def test_visitor_video(self):
        cur = FakeCursor(rowcounts=[1])
        p, conn = _patch(cur)
        with p:
            ok = _run(repo.update_visitor_video("861@c.us", 1))
        self.assertTrue(ok)
        sql, params = cur.executed[0]
        self.assertIn("SET visitor_video = %s", sql)
        self.assertEqual(params, (1, "861@c.us"))
        self.assertEqual(conn.commits, 1)

    def test_visitor_video_failure(self):
        cur = FakeCursor(rowcounts=[0])
        p, _ = _patch(cur)
        with p:
            self.assertFalse(_run(repo.update_visitor_video("861@c.us", 0)))

    def test_project_info_update_hit_single_statement(self):
        cur = FakeCursor(rowcounts=[1])
        p, conn = _patch(cur)
        with p:
            ok = _run(repo.write_client_project_info("861@c.us", '{"details":"x"}'))
        self.assertTrue(ok)
        self.assertEqual(len(cur.executed), 1)
        sql, params = cur.executed[0]
        self.assertIn("UPDATE client_infos SET project_info=%s, time=NOW()", sql)
        self.assertEqual(params, ('{"details":"x"}', "861@c.us"))
        self.assertEqual(conn.commits, 1)

    def test_project_info_falls_back_to_insert(self):
        cur = FakeCursor(rowcounts=[0, 1])
        p, conn = _patch(cur)
        with p:
            ok = _run(repo.write_client_project_info("861@c.us", "payload"))
        self.assertTrue(ok)
        self.assertEqual(len(cur.executed), 2)
        self.assertIn("UPDATE client_infos SET project_info=%s, time=NOW()",
                      cur.executed[0][0])
        self.assertIn("INSERT INTO client_infos (phone_number, project_info, time)",
                      cur.executed[1][0])
        self.assertIn("VALUES (%s,%s,NOW())", cur.executed[1][0])
        self.assertEqual(cur.executed[1][1], ("861@c.us", "payload"))
        self.assertEqual(conn.commits, 1)

    def test_project_info_error_propagates_without_commit(self):
        cur = FakeCursor(raise_on_execute=True)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.write_client_project_info("861@c.us", "payload"))
        self.assertEqual(conn.commits, 0)


class TestEmailManageWrites(unittest.TestCase):
    def test_email_image_url(self):
        cur = FakeCursor(rowcounts=[1])
        p, conn = _patch(cur)
        with p:
            ok = _run(repo.update_email_images_by_phone("http://x/a.png", "861@c.us"))
        self.assertTrue(ok)
        sql, params = cur.executed[0]
        self.assertIn("UPDATE email_manage", sql)
        self.assertIn("SET image_url = %s", sql)
        self.assertIn("WHERE phone_number = %s", sql)
        self.assertEqual(params, ("http://x/a.png", "861@c.us"))
        self.assertEqual(conn.commits, 1)

    def test_email_image_url_no_row(self):
        cur = FakeCursor(rowcounts=[0])
        p, _ = _patch(cur)
        with p:
            self.assertFalse(_run(repo.update_email_images_by_phone("u", "861")))

    def test_email_order_args(self):
        cur = FakeCursor(rowcounts=[1])
        p, conn = _patch(cur)
        with p:
            ok = _run(repo.update_email_args_by_phone("args-json", "861@c.us"))
        self.assertTrue(ok)
        sql, params = cur.executed[0]
        self.assertIn("SET order_args = %s", sql)
        self.assertIn("UPDATE email_manage", sql)
        self.assertEqual(params, ("args-json", "861@c.us"))
        self.assertEqual(conn.commits, 1)

    def test_email_order_args_no_row(self):
        cur = FakeCursor(rowcounts=[0])
        p, _ = _patch(cur)
        with p:
            self.assertFalse(_run(repo.update_email_args_by_phone("a", "861")))

    def test_insert_email_record(self):
        cur = FakeCursor()
        p, conn = _patch(cur)
        with p:
            ok = _run(repo.insert_email_record("861@c.us", "johnny"))
        self.assertTrue(ok)
        sql, params = cur.executed[0]
        self.assertIn("INSERT INTO email_manage (phone_number, recipient, send_time)",
                      sql)
        self.assertIn("VALUES (%s, %s, %s)", sql)
        self.assertEqual(params[0], "861@c.us")
        self.assertEqual(params[1], "johnny")
        self.assertIsInstance(params[2], datetime)
        self.assertEqual(conn.commits, 1)

    def test_insert_email_record_duplicate_is_success(self):
        cur = FakeCursor()

        async def duplicate(sql, params=None):
            raise repo.aiomysql.IntegrityError(1062, "Duplicate entry")

        cur.execute = duplicate
        p, conn = _patch(cur)
        with p:
            self.assertTrue(_run(repo.insert_email_record("861@c.us", "johnny")))
        self.assertEqual(conn.commits, 0)

    def test_insert_email_record_other_integrity_error_raises(self):
        cur = FakeCursor()

        async def boom(sql, params=None):
            raise repo.aiomysql.IntegrityError(1048, "Column cannot be null")

        cur.execute = boom
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(repo.aiomysql.IntegrityError):
                _run(repo.insert_email_record("861@c.us"))
        self.assertEqual(conn.commits, 0)

    def test_insert_email_record_error_propagates(self):
        cur = FakeCursor(raise_on_execute=True)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.insert_email_record("861@c.us"))
        self.assertEqual(conn.commits, 0)


class TestSimpleUpdatesErrorPath(unittest.TestCase):
    """所有「受影响行数决定成败」的单表写：异常向上抛且不 commit。"""

    CASES = [
        (repo.update_client_email_by_phone, ("861@c.us",)),
        (repo.update_client_images_by_phone, ("861@c.us",)),
        (repo.update_client_sent_video, ("861@c.us", 1)),
        (repo.update_visitor_video, ("861@c.us", 1)),
        (repo.update_email_images_by_phone, ("http://x/a.png", "861@c.us")),
        (repo.update_email_args_by_phone, ("A", "861@c.us")),
    ]

    def test_error_propagates_without_commit(self):
        for fn, args in self.CASES:
            with self.subTest(fn=fn.__name__):
                cur = FakeCursor(raise_on_execute=True)
                p, conn = _patch(cur)
                with p:
                    with self.assertRaises(Error):
                        _run(fn(*args))
                self.assertEqual(conn.commits, 0)


class TestBusinessCard(unittest.TestCase):
    def test_uses_customers_recipient(self):
        cur = FakeCursor(fetchone_seq=[{"recipient": "johnny"}], rowcounts=[1])
        p, conn = _patch(cur)
        with p:
            ok = _run(repo.update_client_business_card("861@c.us"))
        self.assertTrue(ok)
        self.assertEqual(len(cur.executed), 2)
        select_sql, select_params = cur.executed[0]
        self.assertIn("SELECT recipient", select_sql)
        self.assertIn("FROM customers", select_sql)
        self.assertEqual(select_params, ("861@c.us",))
        update_sql, update_params = cur.executed[1]
        self.assertIn("UPDATE new_client", update_sql)
        self.assertIn("SET business_card = %s", update_sql)
        self.assertEqual(update_params, ("johnny", "861@c.us"))
        self.assertEqual(conn.commits, 1)

    def test_missing_customer_falls_back_to_aimark(self):
        cur = FakeCursor(fetchone_seq=[None], rowcounts=[1])
        p, _ = _patch(cur)
        with p:
            self.assertTrue(_run(repo.update_client_business_card("861@c.us")))
        self.assertEqual(cur.executed[1][1], ("AiMark", "861@c.us"))

    def test_empty_recipient_falls_back_to_aimark(self):
        cur = FakeCursor(fetchone_seq=[{"recipient": ""}], rowcounts=[1])
        p, _ = _patch(cur)
        with p:
            self.assertTrue(_run(repo.update_client_business_card("861@c.us")))
        self.assertEqual(cur.executed[1][1], ("AiMark", "861@c.us"))

    def test_no_row_returns_false(self):
        cur = FakeCursor(fetchone_seq=[{"recipient": "johnny"}], rowcounts=[0])
        p, _ = _patch(cur)
        with p:
            self.assertFalse(_run(repo.update_client_business_card("861@c.us")))

    def test_error_propagates_without_commit(self):
        cur = FakeCursor(raise_on_execute=True)
        p, conn = _patch(cur)
        with p:
            with self.assertRaises(Error):
                _run(repo.update_client_business_card("861@c.us"))
        self.assertEqual(conn.commits, 0)


_BATCH1_ENDPOINTS = [
    ("/internal/crm/client_infos_email", {"phone_number": "861@c.us"}),
    ("/internal/crm/client_infos_images_incr", {"phone_number": "861@c.us"}),
    ("/internal/crm/client_infos_sent_video",
     {"phone_number": "861@c.us", "value": 1}),
    ("/internal/crm/client_infos_visitor_video",
     {"phone_number": "861@c.us", "value": 1}),
    ("/internal/crm/client_infos_project_info",
     {"phone_number": "861@c.us", "project_info": "x"}),
    ("/internal/crm/email_manage_image_url",
     {"phone_number": "861@c.us", "image_path": "http://x/a.png"}),
    ("/internal/crm/email_manage_order_args",
     {"phone_number": "861@c.us", "order_args": "a"}),
    ("/internal/crm/email_manage_record", {"phone_number": "861@c.us"}),
    ("/internal/crm/new_client_business_card", {"phone_number": "861@c.us"}),
]


class TestBatch1Endpoints(unittest.TestCase):
    def setUp(self):
        os.environ.pop("CRM_INTERNAL_TOKEN", None)
        os.environ.pop("CRM_INTERNAL_TOKEN_REQUIRED", None)

    def tearDown(self):
        os.environ.pop("CRM_INTERNAL_TOKEN", None)
        os.environ.pop("CRM_INTERNAL_TOKEN_REQUIRED", None)

    def test_all_endpoints_reject_bad_token(self):
        os.environ["CRM_INTERNAL_TOKEN"] = "secret"
        for path, payload in _BATCH1_ENDPOINTS:
            with self.subTest(path=path):
                r = client.post(path, json=payload)
                self.assertEqual(r.status_code, 401, path)
                r2 = client.post(path, json=payload,
                                 headers={"X-Internal-Token": "wrong"})
                self.assertEqual(r2.status_code, 401, path)

    def test_good_token_passes(self):
        os.environ["CRM_INTERNAL_TOKEN"] = "secret"
        with patch.object(repo, "update_client_email_by_phone",
                          AsyncMock(return_value=True)):
            r = client.post("/internal/crm/client_infos_email",
                            json={"phone_number": "861@c.us"},
                            headers={"X-Internal-Token": "secret"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])

    def test_all_endpoints_require_phone(self):
        for path, payload in _BATCH1_ENDPOINTS:
            with self.subTest(path=path):
                bad = dict(payload)
                bad["phone_number"] = "  "
                r = client.post(path, json=bad)
                self.assertFalse(r.json()["ok"], path)
                self.assertEqual(r.json()["reason"], "no_identity", path)

    def test_affected_write_ok(self):
        with patch.object(repo, "update_client_email_by_phone",
                          AsyncMock(return_value=True)):
            r = client.post("/internal/crm/client_infos_email",
                            json={"phone_number": "861@c.us"})
        self.assertEqual(r.json(), {"ok": True, "affected": 1})

    def test_affected_write_not_found(self):
        with patch.object(repo, "update_client_images_by_phone",
                          AsyncMock(return_value=False)):
            r = client.post("/internal/crm/client_infos_images_incr",
                            json={"phone_number": "861@c.us"})
        self.assertFalse(r.json()["ok"])
        self.assertEqual(r.json()["reason"], "not_found")

    def test_sent_video_passes_value(self):
        with patch.object(repo, "update_client_sent_video",
                          AsyncMock(return_value=True)) as fn:
            r = client.post("/internal/crm/client_infos_sent_video",
                            json={"phone_number": "861@c.us", "value": 7})
        self.assertTrue(r.json()["ok"])
        fn.assert_awaited_once_with("861@c.us", 7)

    def test_email_image_passes_args_in_repo_order(self):
        with patch.object(repo, "update_email_images_by_phone",
                          AsyncMock(return_value=True)) as fn:
            r = client.post("/internal/crm/email_manage_image_url",
                            json={"phone_number": "861@c.us",
                                  "image_path": "http://x/a.png"})
        self.assertTrue(r.json()["ok"])
        fn.assert_awaited_once_with("http://x/a.png", "861@c.us")

    def test_email_args_passes_args_in_repo_order(self):
        with patch.object(repo, "update_email_args_by_phone",
                          AsyncMock(return_value=True)) as fn:
            r = client.post("/internal/crm/email_manage_order_args",
                            json={"phone_number": "861@c.us", "order_args": "A"})
        self.assertTrue(r.json()["ok"])
        fn.assert_awaited_once_with("A", "861@c.us")

    def test_email_record_ok_and_error(self):
        with patch.object(repo, "insert_email_record",
                          AsyncMock(return_value=True)) as fn:
            r = client.post("/internal/crm/email_manage_record",
                            json={"phone_number": "861@c.us", "recipient": "johnny"})
        self.assertTrue(r.json()["ok"])
        fn.assert_awaited_once_with("861@c.us", "johnny")

    def test_write_failure_not_silent(self):
        with patch.object(repo, "update_visitor_video",
                          AsyncMock(side_effect=RuntimeError("db down"))):
            r = client.post("/internal/crm/client_infos_visitor_video",
                            json={"phone_number": "861@c.us", "value": 1})
        self.assertFalse(r.json()["ok"])
        self.assertEqual(r.json()["reason"], "write_failed")

    def test_business_card_endpoint(self):
        with patch.object(repo, "update_client_business_card",
                          AsyncMock(return_value=True)) as fn:
            r = client.post("/internal/crm/new_client_business_card",
                            json={"phone_number": "861@c.us"})
        self.assertTrue(r.json()["ok"])
        fn.assert_awaited_once_with("861@c.us")


if __name__ == "__main__":
    unittest.main()
