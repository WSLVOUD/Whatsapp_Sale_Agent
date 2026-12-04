"""Phase 13 · Service 层测试：CustomerStateService 语义。"""
import asyncio
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(os.path.dirname(_HERE))
if _V2 not in sys.path:
    sys.path.insert(0, _V2)

from services.customer_state_service import CustomerStateService  # noqa: E402


class FakeBackend:
    def __init__(self, state=None, legacy=None, fail=None):
        self._state = state
        self._legacy = legacy
        self._fail = fail

    async def state(self, phone, recipient):
        if self._fail:
            raise RuntimeError("db down")
        return self._state

    async def legacy(self, phone):
        return self._legacy

    async def set_state(self, phone, recipient, enabled):
        return True

    async def sync(self, phone):
        return None

    async def takeover(self, phone, recipient):
        return None

    async def set_takeover(self, phone, recipient, by, reason):
        return True

    async def clear_takeover(self, phone, recipient):
        return True

    async def mode(self, phone, recipient):
        return "turing"


class TestCustomerStateService(unittest.TestCase):
    def _svc(self, **kw):
        return CustomerStateService(backend=FakeBackend(**kw))

    def test_contact_state_wins(self):
        svc = self._svc(state=1, legacy=0)
        self.assertEqual(asyncio.run(svc.get_customer_ai_state("861@c.us", "sam")), 1)

    def test_falls_back_to_legacy(self):
        svc = self._svc(state=None, legacy=0)
        self.assertEqual(asyncio.run(svc.get_customer_ai_state("861@c.us", "sam")), 0)

    def test_defaults_on_when_missing(self):
        svc = self._svc(state=None, legacy=None)
        self.assertEqual(asyncio.run(svc.get_customer_ai_state("861@c.us", "sam")), 1)

    def test_fail_closed(self):
        svc = self._svc(fail=True)
        self.assertEqual(asyncio.run(svc.get_customer_ai_state("861@c.us", "sam")), 0)

    def test_empty_phone_returns_zero(self):
        svc = self._svc(state=1)
        self.assertEqual(asyncio.run(svc.get_customer_ai_state("", "sam")), 0)

    def test_no_recipient_uses_legacy(self):
        svc = self._svc(state=1, legacy=0)
        self.assertEqual(asyncio.run(svc.get_customer_ai_state("861@c.us")), 0)


if __name__ == "__main__":
    unittest.main()
