"""Phase 27 · CP27-5 task lock tests."""
import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services.task_lock import TaskLock  # noqa: E402


class TestTaskLock(unittest.TestCase):
    def test_second_process_lock_denied(self):
        d = tempfile.mkdtemp()
        import services.task_lock as tl
        if tl.fcntl is None:
            self.skipTest("fcntl unavailable")
        a = TaskLock("unit", d)
        b = TaskLock("unit", d)
        self.assertTrue(a.acquire())
        self.assertFalse(b.acquire())
        a.release()
        self.assertTrue(b.acquire())
        b.release()


if __name__ == "__main__":
    unittest.main()
