"""Phase 25 · CP7w follow notify extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_notify, follow_system_service  # noqa: E402


class TestFollowNotify(unittest.TestCase):
    def test_reexports(self):
        for name in ("impl_is_online", "impl_verify_token_endpoint",
                     "impl_notify_new_msg", "impl_notify_new_customer",
                     "impl_create_alert"):
            self.assertIs(getattr(follow_system_service, name),
                          getattr(follow_notify, name))


if __name__ == "__main__":
    unittest.main()
