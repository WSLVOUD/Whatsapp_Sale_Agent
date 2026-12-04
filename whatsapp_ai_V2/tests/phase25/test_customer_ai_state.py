"""Phase 25 · customer AI state contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import client_data, customer_ai_state  # noqa: E402


class TestCustomerAiStateExtraction(unittest.TestCase):
    def test_reexports(self):
        for name in ("set_client_emoji", "sync_legacy_ai_state",
                     "set_ai_state", "get_ai_state"):
            self.assertIs(getattr(client_data, name),
                          getattr(customer_ai_state, name))


if __name__ == "__main__":
    unittest.main()
