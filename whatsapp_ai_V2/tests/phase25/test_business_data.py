"""Phase 25 · CP6b business module contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import business_data, client_data  # noqa: E402


class TestBusinessDataExtraction(unittest.TestCase):
    def test_legacy_reexports(self):
        for name in ("insert_business", "query_business", "update_business",
                     "delete_business"):
            self.assertIs(getattr(client_data, name),
                          getattr(business_data, name))


if __name__ == "__main__":
    unittest.main()
