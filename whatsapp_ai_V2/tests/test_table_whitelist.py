"""Phase 13 · P0-08：dbchat 动态表名白名单测试（不连数据库）。"""
import asyncio
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(_HERE)
if _V2 not in sys.path:
    sys.path.insert(0, _V2)

os.environ.setdefault("WHATSAPP_MAIL_SENDER_EMAIL", "test@example.com")
os.environ.setdefault("WHATSAPP_MAIL_SENDER_PASSWORD", "test-only")

import api.dbchat as dbchat  # noqa: E402


class TestTableWhitelist(unittest.TestCase):
    def test_history_rejects_unknown_table(self):
        out = asyncio.run(dbchat.get_dbchat_history("861@c.us", "users; DROP TABLE x"))
        self.assertEqual(out["status"], "failed")

    def test_new_chat_rejects_unknown_table(self):
        out = asyncio.run(dbchat.create_new_chat(
            "861@c.us", "hello", "user", "arbitrary_table"))
        self.assertEqual(out["status"], "failed")

    def test_allowed_set(self):
        self.assertEqual(dbchat._ALLOWED_CHAT_TABLES, {"conversations", "sales"})


if __name__ == "__main__":
    unittest.main()
