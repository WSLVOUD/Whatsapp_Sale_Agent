"""Phase 25 · CP7ah text2img extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_system_service, follow_text2img  # noqa: E402


class TestText2Img(unittest.TestCase):
    def test_reexport(self):
        self.assertIs(follow_system_service.impl_text2img,
                      follow_text2img.impl_text2img)


if __name__ == "__main__":
    unittest.main()
