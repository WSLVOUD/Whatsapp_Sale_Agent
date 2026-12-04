"""Phase 25 · CP6g sales data module contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import client_data, sales_data  # noqa: E402


class TestSalesDataExtraction(unittest.TestCase):
    def test_legacy_reexports(self):
        for name in ("get_sales_by_conversation", "update_sales_info",
                     "check_pushname_exists", "update_pushname_by_phone",
                     "insert_sales_record", "update_customer_pushname",
                     "get_or_create_customer"):
            self.assertIs(getattr(client_data, name), getattr(sales_data, name))


if __name__ == "__main__":
    unittest.main()
