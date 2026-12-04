"""Phase 25 · CP7ag customer creation extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_customer_create, follow_system_service  # noqa: E402


class TestCustomerCreate(unittest.TestCase):
    def test_reexports(self):
        for name in ("_disable_ai_for", "_force_ai_on", "impl_create_customer"):
            self.assertIs(getattr(follow_system_service, name),
                          getattr(follow_customer_create, name))


if __name__ == "__main__":
    unittest.main()
