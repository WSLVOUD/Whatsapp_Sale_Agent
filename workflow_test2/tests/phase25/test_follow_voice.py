"""Phase 25 · CP7y follow voice extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_system_service, follow_voice  # noqa: E402


class TestFollowVoice(unittest.TestCase):
    def test_reexports(self):
        for name in ("_asr_provider", "_transcribe_sync", "impl_voice_to_text",
                     "impl_get_media_file_name", "impl_set_media_file_name"):
            self.assertIs(getattr(follow_system_service, name),
                          getattr(follow_voice, name))

    def test_asr_provider_shape(self):
        provider = follow_voice._asr_provider()
        self.assertEqual(len(provider), 4)


if __name__ == "__main__":
    unittest.main()
