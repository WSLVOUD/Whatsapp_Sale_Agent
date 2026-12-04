"""Phase 25 · CP7z follow company extraction."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from services import follow_company, follow_system_service  # noqa: E402


class TestFollowCompany(unittest.TestCase):
    def test_reexports(self):
        for name in ("_clean_company", "_domain_from_email",
                     "extract_company_from_user_info"):
            self.assertIs(getattr(follow_system_service, name),
                          getattr(follow_company, name))

    def test_parse_company(self):
        company, website = follow_company.extract_company_from_user_info(
            '{"company": "Surangel", "website": "surangel.com"}')
        self.assertEqual(company, "Surangel")
        self.assertEqual(website, "surangel.com")
        self.assertEqual(
            follow_company.extract_company_from_user_info("Company: Acme, Website: acme.com")[0],
            "Acme")


if __name__ == "__main__":
    unittest.main()
