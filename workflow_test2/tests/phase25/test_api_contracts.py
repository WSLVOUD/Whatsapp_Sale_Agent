"""Phase 25 · CP8c core API request contracts."""
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from agent_runtime.executor import SalesRequest  # noqa: E402


class TestSalesRequestContract(unittest.TestCase):
    def test_required_fields(self):
        schema = SalesRequest.model_json_schema()
        self.assertEqual(set(schema.get("required", [])), {"input", "ai_response"})

    def test_optional_fields(self):
        model = SalesRequest(input="hi", ai_response="")
        self.assertIsNone(model.recipient)
        self.assertIsNone(model.force_agent)
        self.assertIsNone(model.force_stage)
        self.assertIsNone(model.image_url)

    def test_input_types(self):
        model = SalesRequest(input="x", ai_response="y", recipient="elian.zhu")
        self.assertEqual(model.recipient, "elian.zhu")


class TestIFPRequestContract(unittest.TestCase):
    def test_ifp_request_required_input(self):
        from api.ifp_agent import IFPRequest
        schema = IFPRequest.model_json_schema()
        self.assertIn("input", schema.get("required", []))
        self.assertEqual(IFPRequest(input="hi").ai_response, "human")


if __name__ == "__main__":
    unittest.main()
