"""Phase 25 · CP6 clue module contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import client_data, clue_data  # noqa: E402


class TestClueDataExtraction(unittest.TestCase):
    def test_legacy_reexports(self):
        self.assertIs(client_data.insert_manage_clue, clue_data.insert_manage_clue)
        self.assertIs(client_data.query_manage_clue, clue_data.query_manage_clue)
        self.assertIs(client_data.update_clue, clue_data.update_clue)


if __name__ == "__main__":
    unittest.main()
