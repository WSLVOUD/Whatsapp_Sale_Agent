"""IFP 链路（/db/new_chat）写入来源的测试（不连数据库）。"""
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

import api.dbchat as dbchat  # noqa: E402


class Cur:
    lastrowid = 1

    def __init__(self, state):
        self.state = state

    async def execute(self, sql, args=None):
        self.state["sql"].append((" ".join(str(sql).split()), args))

    async def fetchone(self):
        return None

    async def fetchall(self):
        return []


class Ctx:
    def __init__(self, c):
        self.c = c

    async def __aenter__(self):
        return self.c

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
        return Ctx(Cur(self.state))

    async def commit(self):
        pass


def call(role, chat="hi"):
    state = {"sql": []}
    with patch.object(dbchat, "get_db_connection", lambda *a, **k: Conn(state)):
        asyncio.run(dbchat.create_new_chat(
            userID="8619926823167@c.us", chat=chat, role=role,
            table="conversations", recipient="sam", msg_id="m-test"))
    inserts = [(s, a) for s, a in state["sql"] if s.startswith("INSERT INTO conversations")]
    return inserts


class TestNewChatOrigin(unittest.TestCase):
    def test_customer_message_records_customer_origin(self):
        inserts = call("user")
        self.assertTrue(inserts, "应有 conversations 的 INSERT")
        sql, args = inserts[0]
        self.assertIn("origin", sql)
        self.assertIn("customer", args)

    def test_ai_message_records_ai_origin(self):
        inserts = call("ai")
        self.assertTrue(inserts)
        sql, args = inserts[0]
        self.assertIn("origin", sql)
        self.assertIn("ai", args)

    def test_insert_columns_and_values_match(self):
        sql, args = call("user")[0]
        cols = sql.split("(", 1)[1].split(")", 1)[0].count(",") + 1
        self.assertEqual(cols, len(args), "列数与参数数必须一致")


if __name__ == "__main__":
    unittest.main()
