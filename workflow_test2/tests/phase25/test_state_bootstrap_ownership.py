"""Phase 25 · CP4d state bootstrap ownership."""
import inspect
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql import state_helpers  # noqa: E402


class TestStateBootstrapOwnership(unittest.TestCase):
    def test_ensure_is_noop_without_crm_writes(self):
        src = inspect.getsource(state_helpers.ensure_customer_contact_states)
        self.assertNotIn("INSERT", src)
        self.assertNotIn("UPDATE", src)
        self.assertNotIn("get_db_connection", src)

    def test_noop_is_awaitable(self):
        import asyncio
        self.assertIsNone(asyncio.run(state_helpers.ensure_customer_contact_states()))


if __name__ == "__main__":
    unittest.main()
