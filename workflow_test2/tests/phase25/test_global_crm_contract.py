"""Phase 25 · CP8c global CRM write contract."""
import asyncio
import json
import os
import sys
import unittest

import httpx

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from clients.crm_client import CrmClient  # noqa: E402


class TestGlobalCrmWriteContract(unittest.TestCase):
    def _client(self, seen):
        def handler(request):
            seen.append((request.url.path, json.loads(request.content or b"{}")))
            return httpx.Response(200, json={"ok": True})

        return CrmClient(
            base_url="http://crm.test",
            internal_token="test",
            transport=httpx.MockTransport(handler),
        )

    def test_agent_mode_global(self):
        seen = []
        client = self._client(seen)
        got = asyncio.run(client.set_agent_mode_global("861@c.us", "followup"))
        asyncio.run(client.close())
        self.assertEqual(got, {"ok": True})
        self.assertEqual(seen, [
            ("/internal/crm/agent_mode_global",
             {"phone_number": "861@c.us", "mode": "followup"})])

    def test_followup_state_global(self):
        seen = []
        client = self._client(seen)
        got = asyncio.run(client.set_followup_state_global("861@c.us", 0))
        asyncio.run(client.close())
        self.assertEqual(got, {"ok": True})
        self.assertEqual(seen, [
            ("/internal/crm/followup_state_global",
             {"phone_number": "861@c.us", "enabled": 0})])


if __name__ == "__main__":
    unittest.main()
