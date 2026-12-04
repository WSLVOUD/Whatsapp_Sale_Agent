"""Phase 25 · CP7x follow media extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_media, follow_system_service  # noqa: E402


class TestFollowMedia(unittest.TestCase):
    def test_reexports(self):
        for name in ("get_file_type_by_extension", "_SvcResponse",
                     "_send_media_via_service", "_insert_sent_file_row",
                     "_save_sent_file_to_db", "_recipient_from_internal_token"):
            self.assertIs(getattr(follow_system_service, name),
                          getattr(follow_media, name))

    def test_file_types(self):
        self.assertEqual(follow_media.get_file_type_by_extension("a.JPG"), "image")
        self.assertEqual(follow_media.get_file_type_by_extension("a.mp4"), "video")
        self.assertEqual(follow_media.get_file_type_by_extension("a.pdf"), "document")


if __name__ == "__main__":
    unittest.main()
