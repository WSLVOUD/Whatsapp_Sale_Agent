"""Phase 25 · CP5f email route contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import dbchat, dbchat_email  # noqa: E402


class TestDbchatEmailExtraction(unittest.TestCase):
    def test_route_moved(self):
        new = {r.path for r in dbchat_email.db_email_router.routes}
        old = {r.path for r in dbchat.db_router.routes}
        self.assertIn("/db/email/confirm", new)
        self.assertNotIn("/db/email/confirm", old)

    def test_legacy_attr_exists(self):
        self.assertTrue(callable(dbchat.confirm_email_receipt))


if __name__ == "__main__":
    unittest.main()
