"""阶段六：客户归属口径测试（不连数据库）。

对应实施计划 §2.5：
  * 不得因为一次操作改到其他业务员的客户状态
  * 归属不明确时**不猜**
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

from common_func import client_data as cd          # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(_SERVICE), "workflow_test2"))
from dbmysql import caozuo                          # noqa: E402
from dbmysql import state_helpers                   # noqa: E402
from dbmysql.repositories import customer_state_aux_repository as aux_repo  # noqa: E402


class FakeCursor:
    def __init__(self, state):
        self.state = state
        self.rowcount = 0
        self._row = None
        self._rows = []

    async def execute(self, sql, args=None):
        s = " ".join(str(sql).split())
        self.state["sql"].append((s, args))
        handler = self.state.get("on_execute")
        if handler:
            handler(s, args, self)

    async def fetchone(self):
        return self._row

    async def fetchall(self):
        return self._rows


class Ctx:
    def __init__(self, cur):
        self.cur = cur

    async def __aenter__(self):
        return self.cur

    async def __aexit__(self, *a):
        return False


class Conn:
    def __init__(self, state):
        self.state = state

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def cursor(self, *a, **k):
        return Ctx(FakeCursor(self.state))

    async def commit(self):
        self.state["committed"] = True


def factory(state):
    def _f(*a, **k):
        if state.get("raise"):
            raise RuntimeError("db down")
        return Conn(state)
    return _f


def new_state(on_execute=None):
    return {"sql": [], "on_execute": on_execute, "committed": False}


class TestPhoneOnlySetAiState(unittest.TestCase):
    """不带 recipient 时，不得批量改所有负责人。"""

    def _run(self, owners):
        state = new_state()

        def handler(sql, args, cur):
            if sql.startswith("SELECT DISTINCT recipient"):
                cur._rows = [{"recipient": o} for o in owners]

        state["on_execute"] = handler
        with patch("common_func.db_infra.get_db_connection", factory(state)):
            ok = asyncio.run(cd.set_ai_state("861@c.us", 0))
        return ok, state

    def test_multiple_owners_is_refused(self):
        ok, state = self._run(["johnny", "elian.zhu"])
        self.assertFalse(ok, "多负责人时必须拒绝，而不是全部改写")
        self.assertFalse(
            any(s.startswith("INSERT INTO new_client") for s, _ in state["sql"]),
            "拒绝时不应写 new_client")
        self.assertFalse(
            any(s.startswith("UPDATE customer_contact_states") for s, _ in state["sql"]),
            "拒绝时不应改任何人的状态")

    def test_single_owner_is_scoped(self):
        ok, state = self._run(["johnny"])
        self.assertTrue(ok)
        updates = [(s, a) for s, a in state["sql"]
                   if s.startswith("UPDATE customer_contact_states")]
        self.assertEqual(len(updates), 1)
        sql, args = updates[0]
        self.assertIn("recipient", sql)
        self.assertEqual(args, (0, "861@c.us", "johnny"))

    def test_no_owner_only_writes_legacy(self):
        ok, state = self._run([])
        self.assertTrue(ok)
        self.assertTrue(any(s.startswith("INSERT INTO new_client") for s, _ in state["sql"]))
        self.assertFalse(
            any(s.startswith("UPDATE customer_contact_states") for s, _ in state["sql"]))


class TestResolveRecipient(unittest.TestCase):
    """6003 未传 recipient 时的归属解析：多负责人不猜。"""

    def _run(self, owners=None, raise_=False):
        state = new_state()

        def handler(sql, args, cur):
            if sql.startswith("SELECT DISTINCT recipient"):
                cur._rows = [{"recipient": o} for o in (owners or [])]

        state["on_execute"] = handler
        state["raise"] = raise_
        with patch.object(aux_repo, "get_db_connection", factory(state)):
            return asyncio.run(caozuo._resolve_recipient("861@c.us"))

    def test_single_owner_resolved(self):
        self.assertEqual(self._run(["johnny"]), "johnny")

    def test_multiple_owners_not_guessed(self):
        self.assertEqual(self._run(["johnny", "elian.zhu"]), "")

    def test_no_owner_returns_empty(self):
        self.assertEqual(self._run([]), "")

    def test_db_error_returns_empty(self):
        self.assertEqual(self._run([], raise_=True), "")


if __name__ == "__main__":
    unittest.main()
