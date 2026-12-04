"""Phase 27 · CP27-8 observability tests."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import observability as obs  # noqa: E402


class TestObservability(unittest.TestCase):
    def test_mask_phone(self):
        self.assertEqual(obs.mask_phone("8619926823167"), "8619******167")
        self.assertEqual(obs.mask_phone(""), "***")

    def test_event_has_correlation(self):
        obs.set_correlation_id("corr-1")
        payload = obs.event("send.start", phone=obs.mask_phone("8619926823167"),
                            action_id="a1")
        self.assertEqual(payload["correlation_id"], "corr-1")
        self.assertEqual(payload["event"], "send.start")
        self.assertNotIn("8619926823167", str(payload))


if __name__ == "__main__":
    unittest.main()
