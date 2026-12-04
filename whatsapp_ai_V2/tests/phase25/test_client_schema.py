"""Phase 25 · CP6p client schema extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from common_func import client_data, client_schema  # noqa: E402


class TestClientSchema(unittest.TestCase):
    def test_reexports(self):
        self.assertIs(client_data.ensure_contact_isolation_schema,
                      client_schema.ensure_contact_isolation_schema)
        self.assertIs(client_data._archive_instance_enabled,
                      client_schema._archive_instance_enabled)


if __name__ == "__main__":
    unittest.main()
