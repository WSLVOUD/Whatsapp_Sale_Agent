"""Phase 25 · CP7ab follow upload extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_system_service, follow_upload  # noqa: E402


class TestFollowUpload(unittest.TestCase):
    def test_reexport(self):
        self.assertIs(follow_system_service.impl_send_file,
                      follow_upload.impl_send_file)

    def test_signature_shape(self):
        params = follow_upload.impl_send_file.__code__.co_varnames[
            :follow_upload.impl_send_file.__code__.co_argcount]
        for name in ("request", "token", "to", "instanceid", "file"):
            self.assertIn(name, params)


if __name__ == "__main__":
    unittest.main()
