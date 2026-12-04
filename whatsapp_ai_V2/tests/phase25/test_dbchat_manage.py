"""Phase 25 · CP5g dbchat manage routes contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import dbchat, dbchat_manage  # noqa: E402


class TestDbchatManageExtraction(unittest.TestCase):
    def test_routes_moved(self):
        new = {(r.path, m) for r in dbchat_manage.db_manage_router.routes
               for m in (r.methods or ())}
        old = {(r.path, m) for r in dbchat.db_router.routes
               for m in (r.methods or ())}
        self.assertIn(("/db/chat_history", "DELETE"), new)
        self.assertIn(("/db/new_chat", "GET"), new)
        self.assertIn(("/db/new_chat", "PATCH"), new)
        self.assertNotIn(("/db/chat_history", "DELETE"), old)
        self.assertNotIn(("/db/new_chat", "GET"), old)
        self.assertNotIn(("/db/new_chat", "PATCH"), old)

    def test_legacy_attrs_exist(self):
        self.assertTrue(callable(dbchat.delete_client_by_phone))
        self.assertTrue(callable(dbchat.get_new_chat))


if __name__ == "__main__":
    unittest.main()
