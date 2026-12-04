"""Phase 25 · CP6d legacy client module contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import client_data, legacy_client_data  # noqa: E402


class TestLegacyClientDataExtraction(unittest.TestCase):
    def test_legacy_reexports(self):
        for name in ("get_client_by_phone", "customers_tables",
                     "get_recipient_by_phone", "get_country_by_phone",
                     "delete_client_by_phone", "query_client_by_phone",
                     "query_card_by_phone", "update_client_email_by_phone",
                     "update_client_locker"):
            self.assertIs(getattr(client_data, name),
                          getattr(legacy_client_data, name))


if __name__ == "__main__":
    unittest.main()
