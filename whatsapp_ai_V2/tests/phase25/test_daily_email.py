"""Phase 25 · CP5i daily email route contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import dbchat, dbchat_email_report  # noqa: E402


class TestDailyEmailExtraction(unittest.TestCase):
    def test_route_moved(self):
        new = {(r.path, m) for r in dbchat_email_report.db_email_report_router.routes
               for m in (r.methods or ())}
        old = {(r.path, m) for r in dbchat.db_router.routes
               for m in (r.methods or ())}
        self.assertIn(("/db/email", "POST"), new)
        self.assertNotIn(("/db/email", "POST"), old)

    def test_legacy_attr_exists(self):
        self.assertTrue(callable(dbchat.daily_email))


if __name__ == "__main__":
    unittest.main()
