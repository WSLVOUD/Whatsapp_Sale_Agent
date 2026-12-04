"""Phase 26 · 冻结：官网线索轮询/轮次逻辑不得修改。"""
import hashlib
import inspect
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

# Phase26 基线哈希；任何逻辑改动都必须先由人工批准并更新冻结记录。
_EXPECTED = "ff0eb58b2ad7917e60263ab1485b928e45edc43ee2a95732181b3a6dba3f631f"


class TestWebsiteLeadRoundFrozen(unittest.TestCase):
    def test_function_hash_unchanged(self):
        from common_func import client_data
        src = inspect.getsource(client_data.advance_round_if_website_lead)
        self.assertEqual(hashlib.sha256(src.encode()).hexdigest(), _EXPECTED)

    def test_poll_order_unchanged(self):
        from common_func import client_data
        self.assertEqual(client_data.POLL_ORDER, [
            'elian', 'ethan', 'johnny', 'flori', 'elian', 'ethan', 'johnny',
            'elian', 'ethan', 'elian'])


if __name__ == "__main__":
    unittest.main()
