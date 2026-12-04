"""Phase 25 · CP7u misc API extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agent_runtime import executor, misc_api  # noqa: E402


class TestMiscApi(unittest.TestCase):
    def test_reexports(self):
        for name in ("impl_translate_text", "impl_call_ds", "impl_gate_stats",
                     "_TRANSLATE_LANGS"):
            self.assertIs(getattr(executor, name), getattr(misc_api, name))


if __name__ == "__main__":
    unittest.main()
