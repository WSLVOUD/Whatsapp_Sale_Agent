"""阶段十二：上线后只读验证脚本的离线测试（不发网络请求）。"""
import contextlib
import importlib.util
import io
import sys
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve()
_ROOT = _HERE.parents[2]
_TOOL = _ROOT / "workflow_test2" / "tools" / "verify_post_deploy.py"

_spec = importlib.util.spec_from_file_location("verify_post_deploy", _TOOL)
vp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vp)


class TestCanAiPayload(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(vp.check_can_ai({"allow": True, "reason": "ok"}), [])

    def test_deny_with_reason_ok(self):
        self.assertEqual(vp.check_can_ai({"allow": False, "reason": "takeover"}), [])

    def test_missing_fields(self):
        self.assertTrue(vp.check_can_ai({}))
        self.assertTrue(vp.check_can_ai({"allow": True}))
        self.assertTrue(vp.check_can_ai({"reason": "ok"}))

    def test_wrong_type(self):
        self.assertTrue(vp.check_can_ai({"allow": "true", "reason": "ok"}))

    def test_allow_without_ok_reason(self):
        self.assertTrue(vp.check_can_ai({"allow": True, "reason": ""}))

    def test_not_dict(self):
        self.assertTrue(vp.check_can_ai("oops"))


class TestGateStatsPayload(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(
            vp.check_gate_stats({"total": 0, "counts": {}, "last": {}}), [])

    def test_missing(self):
        self.assertTrue(vp.check_gate_stats({}))
        self.assertTrue(vp.check_gate_stats({"total": 1}))

    def test_wrong_types(self):
        self.assertTrue(vp.check_gate_stats({"total": "1", "counts": {}, "last": {}}))
        self.assertTrue(vp.check_gate_stats({"total": 1, "counts": [], "last": {}}))


class TestOwnerPayload(unittest.TestCase):
    def test_single_owner(self):
        self.assertEqual(
            vp.check_owner({"state": "success", "recipient": "johnny",
                            "recipients": ["johnny"]}), [])

    def test_multi_owner_must_not_pick_one(self):
        self.assertEqual(
            vp.check_owner({"state": "success", "recipient": "",
                            "recipients": ["johnny", "elian.zhu"]}), [])
        self.assertTrue(
            vp.check_owner({"state": "success", "recipient": "johnny",
                            "recipients": ["johnny", "elian.zhu"]}))

    def test_inconsistent_single(self):
        self.assertTrue(
            vp.check_owner({"state": "success", "recipient": "a",
                            "recipients": ["b"]}))

    def test_failed_state_allowed(self):
        self.assertEqual(vp.check_owner({"state": "failed"}), [])

    def test_unknown_state(self):
        self.assertTrue(vp.check_owner({"state": "weird"}))


class TestMainExitCode(unittest.TestCase):
    def _run(self, responses):
        def fake_get(url, token=""):
            for key, value in responses.items():
                if key in url:
                    return value
            return 200, {}

        old = vp._get
        vp._get = fake_get
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                code = vp.main(["--phone", "861@c.us", "--recipient", "johnny"])
        finally:
            vp._get = old
        return code, buf.getvalue()

    def test_all_pass(self):
        code, out = self._run({
            "/docs": (200, {}),
            "/client/can_ai": (200, {"allow": True, "reason": "ok"}),
            "/agents/gate_stats": (200, {"total": 0, "counts": {}, "last": {}}),
            "/follower/owner": (200, {"state": "success", "recipient": "johnny",
                                      "recipients": ["johnny"]}),
        })
        self.assertEqual(code, 0, out)
        self.assertIn("5/5", out)

    def test_one_failure(self):
        code, out = self._run({
            "/docs": (200, {}),
            "/client/can_ai": (200, {"allow": True, "reason": ""}),
            "/agents/gate_stats": (200, {"total": 0, "counts": {}, "last": {}}),
            "/follower/owner": (200, {"state": "success", "recipient": "johnny",
                                      "recipients": ["johnny"]}),
        })
        self.assertEqual(code, 1)
        self.assertIn("[FAIL] 6001 /client/can_ai", out)

    def test_http_error_counts_as_failure(self):
        code, out = self._run({
            "/docs": (200, {}),
            "/client/can_ai": (500, "err"),
            "/agents/gate_stats": (200, {"total": 0, "counts": {}, "last": {}}),
            "/follower/owner": (200, {"state": "failed"}),
        })
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
