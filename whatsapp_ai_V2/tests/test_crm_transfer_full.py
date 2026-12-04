"""Phase 13：6001 `transfer_customer` 与 6003 原实现完全等价的离线测试。

用 FakeConnection / FakeCursor，不连数据库：
- 6 类 SQL（customers / sales / customer_contacts / customer_contact_states /
  highseas / new_client）都执行，且顺序与 6003 一致；
- sales 存在则 UPDATE、不存在则 INSERT（conversation_id = phone+recipient）；
- customer_contact_states 带 followup_state，并带 ON DUPLICATE KEY UPDATE；
- 单连接、单次 commit；
- 任意 SQL 抛异常 → rollback、不 commit、返回 ok=False（不向上抛）；
- new_client 失败被忽略，其它表仍提交（与 6003 一致）。
"""
import asyncio
import os
import re
import sys
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_S1 = os.path.dirname(_HERE)
if _S1 not in sys.path:
    sys.path.insert(0, _S1)

os.environ.setdefault("WHATSAPP_DB_HOST", "127.0.0.1")
os.environ.setdefault("WHATSAPP_DB_PORT", "3306")
os.environ.setdefault("WHATSAPP_DB_NAME", "unused")
os.environ.setdefault("WHATSAPP_DB_USER", "unused")
os.environ.setdefault("WHATSAPP_DB_PASSWORD", "unused")

from services import customer_transfer_service as repo  # noqa: E402


def _transfer(*args, **kwargs):
    """Phase 21：交接实现已从 Repository 迁到 Service。"""
    return repo.CustomerTransferService().transfer_customer(*args, **kwargs)


def _run(coro):
    return asyncio.run(coro)


def _norm(sql):
    return re.sub(r"\s+", " ", sql).strip()


def _forbid_db(*args, **kwargs):
    raise AssertionError("参数非法时不应访问数据库")


class FakeCursor:
    def __init__(self, rows=None, fail_on=None):
        self.executed = []
        self._rows = list(rows or [])
        self._fail_on = fail_on
        self.rowcount = 0

    async def execute(self, sql, params=None):
        if self._fail_on and self._fail_on in sql:
            raise RuntimeError(f"boom: {self._fail_on}")
        self.executed.append((_norm(sql), params))
        head = sql.lstrip().upper()
        self.rowcount = 0 if head.startswith("SELECT") else 1
        return self.rowcount

    async def fetchone(self):
        return self._rows[0] if self._rows else None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.commit_calls = 0
        self.rollback_calls = 0

    def cursor(self, *args, **kwargs):
        return self._cursor

    async def commit(self):
        self.commit_calls += 1

    async def rollback(self):
        self.rollback_calls += 1


class FakeCM:
    def __init__(self, conn):
        self._conn = conn
        self.enter_calls = 0

    async def __aenter__(self):
        self.enter_calls += 1
        return self._conn

    async def __aexit__(self, *exc):
        return False


def _patch_db(cursor):
    conn = FakeConnection(cursor)
    cm = FakeCM(conn)
    patcher = patch.object(repo, "get_db_connection", lambda: cm)
    return patcher, conn, cm


def _sql_keywords(executed):
    """把 (sql, params) 列表压成便于断言的「动作 + 表」序列。"""
    out = []
    for sql, _params in executed:
        s = sql.upper()
        if s.startswith("UPDATE CUSTOMERS"):
            out.append("UPDATE customers")
        elif s.startswith("DELETE FROM SALES"):
            out.append("DELETE sales")
        elif s.startswith("SELECT ID FROM SALES"):
            out.append("SELECT sales")
        elif s.startswith("UPDATE SALES"):
            out.append("UPDATE sales")
        elif s.startswith("INSERT INTO SALES"):
            out.append("INSERT sales")
        elif s.startswith("DELETE FROM CUSTOMER_CONTACTS"):
            out.append("DELETE customer_contacts")
        elif s.startswith("INSERT IGNORE INTO CUSTOMER_CONTACTS"):
            out.append("INSERT customer_contacts")
        elif s.startswith("DELETE FROM CUSTOMER_CONTACT_STATES"):
            out.append("DELETE customer_contact_states")
        elif s.startswith("INSERT INTO CUSTOMER_CONTACT_STATES"):
            out.append("INSERT customer_contact_states")
        elif s.startswith("DELETE FROM HIGHSEAS"):
            out.append("DELETE highseas")
        elif s.startswith("INSERT INTO NEW_CLIENT"):
            out.append("INSERT new_client")
        else:
            out.append(s[:40])
    return out


class TestTransferFullFlow(unittest.TestCase):
    def test_full_flow_existing_sales_updates_and_single_commit(self):
        cur = FakeCursor(rows=[{"id": 9}])
        p, conn, cm = _patch_db(cur)
        with p:
            result = _run(_transfer("861@c.us", "johnny", 2))

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["phone"], "861@c.us")
        self.assertEqual(result["recipient"], "johnny")
        self.assertEqual(result["state"], 2)
        self.assertEqual(result["customers"], 1)
        self.assertEqual(result["sales_deleted"], 1)
        self.assertEqual(result["sales"], 1)
        self.assertEqual(result["contacts_deleted"], 1)
        self.assertEqual(result["states_deleted"], 1)
        self.assertEqual(result["states"], 1)
        self.assertEqual(result["highseas_deleted"], 1)

        self.assertEqual(_sql_keywords(cur.executed), [
            "UPDATE customers",
            "DELETE sales",
            "SELECT sales",
            "UPDATE sales",
            "DELETE customer_contacts",
            "INSERT customer_contacts",
            "DELETE customer_contact_states",
            "INSERT customer_contact_states",
            "DELETE highseas",
            "INSERT new_client",
        ])
        self.assertEqual(cm.enter_calls, 1, "必须复用同一个连接")
        self.assertEqual(conn.commit_calls, 1, "必须只 commit 一次")
        self.assertEqual(conn.rollback_calls, 0)

    def test_sql_semantics(self):
        cur = FakeCursor(rows=[{"id": 9}])
        p, _conn, _cm = _patch_db(cur)
        with p:
            _run(_transfer("861@c.us", "johnny", 2))

        by_head = {_sql_keywords([item])[0]: item for item in cur.executed}

        sql, params = by_head["UPDATE customers"]
        self.assertIn("SET recipient=%s, state_follow=%s", sql)
        self.assertEqual(params, ("johnny", 2, "861@c.us"))

        sql, params = by_head["DELETE sales"]
        self.assertIn("recipient<>%s", sql)
        self.assertEqual(params, ("861@c.us", "johnny"))

        sql, params = by_head["SELECT sales"]
        self.assertIn("LIMIT 1", sql)
        self.assertEqual(params, ("861@c.us", "johnny"))

        sql, params = by_head["UPDATE sales"]
        self.assertIn("state_follow=%s, time=NOW()", sql)
        self.assertEqual(params, (2, "861@c.us", "johnny"))

        sql, params = by_head["DELETE customer_contacts"]
        self.assertIn("WHERE phone_number=%s", sql)
        self.assertEqual(params, ("861@c.us",))

        sql, params = by_head["INSERT customer_contacts"]
        self.assertIn(
            "INSERT IGNORE INTO customer_contacts (phone_number, recipient)", sql)
        self.assertEqual(params, ("861@c.us", "johnny"),
                         "交接后必须给新主负责人补一行关系，6001 客户列表靠它过滤")

        sql, params = by_head["INSERT customer_contact_states"]
        self.assertIn("(phone_number, recipient, ai_state, agent_mode, "
                      "followup_state)", sql)
        self.assertIn("VALUES (%s, %s, 0, 'turing', 0)", sql)
        self.assertIn("ON DUPLICATE KEY UPDATE ai_state=0", sql)
        self.assertIn("agent_mode='turing'", sql)
        self.assertIn("followup_state=0", sql)
        self.assertEqual(params, ("861@c.us", "johnny"))

        sql, params = by_head["INSERT new_client"]
        self.assertIn("(phone_number, ai_state) VALUES (%s, 0)", sql)
        self.assertIn("ON DUPLICATE KEY UPDATE ai_state=0", sql)
        self.assertEqual(params, ("861@c.us",))

    def test_missing_sales_row_inserts_with_conversation_id(self):
        cur = FakeCursor(rows=[])
        p, conn, _cm = _patch_db(cur)
        with p:
            result = _run(_transfer("861@c.us", "johnny", 0))

        self.assertTrue(result["ok"], result)
        self.assertNotIn("UPDATE sales", _sql_keywords(cur.executed))
        inserted = [item for item in cur.executed
                    if _norm(item[0]).upper().startswith("INSERT INTO SALES")]
        self.assertEqual(len(inserted), 1)
        sql, params = inserted[0]
        self.assertIn("(phone_number, conversation_id, time, recipient, "
                      "state_follow)", sql)
        self.assertIn("NOW()", sql)
        self.assertEqual(params, ("861@c.us", "861@c.us+johnny", "johnny", 0))
        self.assertEqual(conn.commit_calls, 1)


class TestTransferRollback(unittest.TestCase):
    def test_exception_rolls_back_and_does_not_commit(self):
        cur = FakeCursor(rows=[], fail_on="DELETE FROM highseas")
        p, conn, _cm = _patch_db(cur)
        with p:
            result = _run(_transfer("861@c.us", "johnny", 0))

        self.assertFalse(result["ok"])
        self.assertIn("boom", result["error"])
        self.assertEqual(conn.rollback_calls, 1)
        self.assertEqual(conn.commit_calls, 0)
        self.assertEqual(len(cur.executed), 8)  # 到 highseas 之前已执行 8 条

    def test_new_client_failure_is_ignored_and_commit_still_happens(self):
        cur = FakeCursor(rows=[], fail_on="INSERT INTO new_client")
        p, conn, _cm = _patch_db(cur)
        with p:
            result = _run(_transfer("861@c.us", "johnny", 0))

        self.assertTrue(result["ok"], result)
        self.assertEqual(conn.commit_calls, 1)
        self.assertEqual(conn.rollback_calls, 0)
        self.assertIn("INSERT customer_contact_states",
                      _sql_keywords(cur.executed))


class TestTransferValidation(unittest.TestCase):
    def test_empty_phone_or_recipient_returns_error_without_db(self):
        with patch.object(repo, "get_db_connection", _forbid_db):
            a = _run(_transfer("", "johnny", 0))
            b = _run(_transfer("861@c.us", "  ", 0))
        self.assertFalse(a["ok"])
        self.assertFalse(b["ok"])
        self.assertIn("不能为空", a["error"])

    def test_phone_and_recipient_are_stripped(self):
        cur = FakeCursor(rows=[])
        p, _conn, _cm = _patch_db(cur)
        with p:
            result = _run(_transfer(" 861@c.us ", " johnny ", 0))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["phone"], "861@c.us")
        self.assertEqual(result["recipient"], "johnny")
        self.assertEqual(cur.executed[0][1], ("johnny", 0, "861@c.us"))


if __name__ == "__main__":
    unittest.main()
