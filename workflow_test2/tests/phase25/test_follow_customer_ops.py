"""Phase 25 · CP7ai customer ops extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_customer_ops, follow_system_service  # noqa: E402


class TestCustomerOps(unittest.TestCase):
    def test_reexports(self):
        for name in ("impl_get_customer", "impl_update_pushname",
                     "impl_read_owner", "mark_human_sent"):
            self.assertIs(getattr(follow_system_service, name),
                          getattr(follow_customer_ops, name))


if __name__ == "__main__":
    unittest.main()
