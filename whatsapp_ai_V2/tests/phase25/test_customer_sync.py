"""Phase 25 · CP6o customer sync extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import client_data, customer_sync  # noqa: E402


class TestCustomerSyncExtraction(unittest.TestCase):
    def test_reexports(self):
        self.assertIs(client_data.sync_to_customers,
                      customer_sync.sync_to_customers)
        self.assertIs(client_data.update_client_business_card,
                      customer_sync.update_client_business_card)


if __name__ == "__main__":
    unittest.main()
