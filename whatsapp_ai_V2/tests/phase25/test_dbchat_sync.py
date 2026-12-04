"""Phase 25 · CP5e sync route contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import dbchat, dbchat_sync  # noqa: E402


class TestDbchatSyncExtraction(unittest.TestCase):
    def test_route_moved(self):
        new = {r.path for r in dbchat_sync.db_sync_router.routes}
        old = {r.path for r in dbchat.db_router.routes}
        self.assertIn("/db/sync", new)
        self.assertNotIn("/db/sync", old)

    def test_extract_fields(self):
        got = dbchat_sync.extract_user_info(
            "Name: Ada, Email: a@b.com, Website: https://x.test")
        self.assertEqual(got["name"], "Ada")
        self.assertEqual(got["email"], "a@b.com")
        self.assertEqual(got["website"], "https://x.test")


if __name__ == "__main__":
    unittest.main()
