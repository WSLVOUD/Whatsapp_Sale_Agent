"""Phase 25 · CP7an executor image API extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agent_runtime import executor, image_api  # noqa: E402


class TestImageApi(unittest.TestCase):
    def test_reexports(self):
        self.assertIs(executor.impl_send_to_customer,
                      image_api.impl_send_to_customer)
        self.assertIs(executor.impl_regenerate_page,
                      image_api.impl_regenerate_page)


if __name__ == "__main__":
    unittest.main()
