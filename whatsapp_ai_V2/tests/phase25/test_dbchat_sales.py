"""Phase 25 · CP5b sales routes contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from api import dbchat, dbchat_sales  # noqa: E402


class TestDbchatSalesExtraction(unittest.TestCase):
    def test_routes_moved(self):
        new = {r.path for r in dbchat_sales.db_sales_router.routes}
        old = {r.path for r in dbchat.db_router.routes}
        self.assertIn("/db/sales", new)
        self.assertIn("/db/sales_name", new)
        self.assertNotIn("/db/sales", old)
        self.assertNotIn("/db/sales_name", old)

    def test_legacy_attrs_exist(self):
        self.assertTrue(callable(dbchat.record_sales))
        self.assertTrue(callable(dbchat.update_name))


if __name__ == "__main__":
    unittest.main()
