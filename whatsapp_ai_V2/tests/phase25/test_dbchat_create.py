"""Phase 25 · CP5i dbchat create route contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import dbchat, dbchat_create  # noqa: E402


class TestDbchatCreateExtraction(unittest.TestCase):
    def test_post_route_moved(self):
        new = {(r.path, m) for r in dbchat_create.db_create_router.routes
               for m in (r.methods or ())}
        old = {(r.path, m) for r in dbchat.db_router.routes
               for m in (r.methods or ())}
        self.assertIn(("/db/new_chat", "POST"), new)
        self.assertNotIn(("/db/new_chat", "POST"), old)

    def test_legacy_attr_exists(self):
        self.assertTrue(callable(dbchat.create_new_chat))


if __name__ == "__main__":
    unittest.main()
