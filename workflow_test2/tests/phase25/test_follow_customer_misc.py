"""Phase 25 · CP7aj customer misc extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_customer_misc, follow_system_service  # noqa: E402


class TestCustomerMisc(unittest.TestCase):
    def test_reexports(self):
        for name in ("impl_set_stars", "impl_get_mike",
                     "impl_take_over_customer", "impl_get_highseas",
                     "impl_contact_history", "impl_process_expireds"):
            self.assertIs(getattr(follow_system_service, name),
                          getattr(follow_customer_misc, name))


if __name__ == "__main__":
    unittest.main()
