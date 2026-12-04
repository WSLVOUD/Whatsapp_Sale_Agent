"""Phase 25 · CP6f email data module contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import client_data, email_data  # noqa: E402


class TestEmailDataExtraction(unittest.TestCase):
    def test_legacy_reexports(self):
        for name in ("insert_email_record", "insert_NewClient",
                     "query_mails_by_recipient"):
            self.assertIs(getattr(client_data, name), getattr(email_data, name))


if __name__ == "__main__":
    unittest.main()
