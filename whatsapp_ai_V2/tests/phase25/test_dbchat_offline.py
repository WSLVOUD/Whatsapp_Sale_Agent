"""Phase 25 · CP5c offline routes contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import dbchat, dbchat_offline  # noqa: E402


class TestDbchatOfflineExtraction(unittest.TestCase):
    def test_routes_moved(self):
        new = {r.path for r in dbchat_offline.db_offline_router.routes}
        old = {r.path for r in dbchat.db_router.routes}
        self.assertIn("/db/offline-messages", new)
        self.assertIn("/db/offline-messages/ack", new)
        self.assertNotIn("/db/offline-messages", old)
        self.assertNotIn("/db/offline-messages/ack", old)

    def test_legacy_attrs_exist(self):
        self.assertTrue(callable(dbchat.get_offline_messages))
        self.assertTrue(callable(dbchat.ack_offline_messages))


if __name__ == "__main__":
    unittest.main()
