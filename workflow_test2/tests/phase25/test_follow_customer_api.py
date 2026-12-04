"""Phase 25 · CP7ac follow customer API extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_customer_api, follow_system_service  # noqa: E402


class TestFollowCustomerApi(unittest.TestCase):
    def test_reexports(self):
        for name in ("impl_update_client_info_endpoint",
                     "impl_read_company_research",
                     "impl_run_company_research"):
            self.assertIs(getattr(follow_system_service, name),
                          getattr(follow_customer_api, name))


if __name__ == "__main__":
    unittest.main()
