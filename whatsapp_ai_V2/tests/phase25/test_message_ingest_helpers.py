"""Phase 25 · CP6i message ingest helper contract."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import client_data, message_ingest_helpers  # noqa: E402


class TestMessageIngestExtraction(unittest.TestCase):
    def test_legacy_reexports(self):
        for name in ("_mirror_to_conversations", "_auto_capture_contact",
                     "_trigger_profile_analyze", "_kick_profile_analyze"):
            self.assertIs(getattr(client_data, name),
                          getattr(message_ingest_helpers, name))


if __name__ == "__main__":
    unittest.main()
