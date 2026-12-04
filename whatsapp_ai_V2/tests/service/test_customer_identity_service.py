"""Phase 13 · Service 层测试：CustomerIdentityService。"""
import asyncio
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(os.path.dirname(_HERE))
if _V2 not in sys.path:
    sys.path.insert(0, _V2)

from services.customer_identity_service import (  # noqa: E402
    is_supported_customer_identity, lookup_candidates, parse_identity, resolve_identity)


class TestParseIdentity(unittest.TestCase):
    def test_chat_id(self):
        ident = parse_identity("8613800000000@c.us")
        self.assertEqual(ident.phone, "8613800000000")
        self.assertEqual(ident.identity_type, "chat_id")

    def test_lid_not_phone(self):
        ident = parse_identity("123456@lid")
        self.assertEqual(ident.identity_type, "lid")
        self.assertEqual(ident.resolution_status, "unresolved_lid")
        self.assertEqual(ident.phone, "")

    def test_group(self):
        ident = parse_identity("120363@g.us")
        self.assertEqual(ident.identity_type, "group")
        self.assertEqual(ident.resolution_status, "unsupported_group")

    def test_empty(self):
        self.assertEqual(parse_identity("").resolution_status, "missing")

    def test_invalid(self):
        self.assertEqual(parse_identity("abc").resolution_status, "invalid")


class TestSupported(unittest.TestCase):
    def test_matrix(self):
        self.assertTrue(is_supported_customer_identity("8613800000000@c.us"))
        self.assertTrue(is_supported_customer_identity("8613800000000@s.whatsapp.net"))
        self.assertTrue(is_supported_customer_identity("8613800000000"))
        self.assertFalse(is_supported_customer_identity("123@lid"))
        self.assertFalse(is_supported_customer_identity("120363@g.us"))
        self.assertFalse(is_supported_customer_identity(""))
        self.assertFalse(is_supported_customer_identity("abc"))


class TestResolve(unittest.TestCase):
    def test_candidates_include_raw_and_digits(self):
        ident = parse_identity("8613800000000@c.us")
        cands = lookup_candidates(ident)
        self.assertIn("8613800000000@c.us", cands)
        self.assertIn("8613800000000", cands)

    def test_ambiguous(self):
        async def fetcher(cand):
            return {"id": 1 if cand == "8613800000000@c.us" else 2}

        ident = asyncio.run(resolve_identity("8613800000000@c.us", fetcher))
        self.assertEqual(ident.resolution_status, "ambiguous")
        self.assertIsNone(ident.customer_id)

    def test_lid_not_resolved(self):
        async def fetcher(cand):
            return {"id": 1}

        ident = asyncio.run(resolve_identity("123@lid", fetcher))
        self.assertEqual(ident.resolution_status, "unresolved_lid")
        self.assertIsNone(ident.customer_id)


if __name__ == "__main__":
    unittest.main()
