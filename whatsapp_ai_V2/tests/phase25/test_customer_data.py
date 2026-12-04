"""Phase 25 · CP6c customer data module contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import client_data, customer_data  # noqa: E402


class TestCustomerDataExtraction(unittest.TestCase):
    def test_legacy_reexports(self):
        for name in ("query_customers", "update_customer",
                     "query_public_customers", "update_public_customer"):
            self.assertIs(getattr(client_data, name), getattr(customer_data, name))


if __name__ == "__main__":
    unittest.main()
