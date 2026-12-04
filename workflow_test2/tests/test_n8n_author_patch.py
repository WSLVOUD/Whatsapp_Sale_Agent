"""离线测试：n8n author 参数补丁。"""
import importlib.util
import json
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_TOOL = _ROOT / "workflow_test2" / "tools" / "n8n_patch_author.py"
_WF = _ROOT / "backup" / "n8n_prod_export" / "patched2"

_spec = importlib.util.spec_from_file_location("n8n_patch_author", _TOOL)
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)

WORKFLOWS = ["elian", "ethan", "flori", "johnny", "ifp_flow"]


def load(name):
    d = json.loads((_WF / f"{name}.patched.json").read_text(encoding="utf-8"))
    return d[0] if isinstance(d, list) else d


class TestPatch(unittest.TestCase):
    def test_adds_author_param(self):
        for name in WORKFLOWS:
            wf = load(name)
            before = len(wf["nodes"])
            patched, _ = tool.patch_workflow(wf)
            self.assertEqual(len(patched["nodes"]), before, name)
            node = tool._find(patched, tool.NODE)
            params = {p["name"]: p["value"] for p in
                      node["parameters"]["queryParameters"]["parameters"]}
            self.assertIn("author", params, name)
            self.assertIn("body.data?.author", params["author"], name)
            self.assertEqual(str(params["from_me"]).lower(), "true", name)
            conds = (tool._find(patched, tool.CONDITION_NODE)["parameters"]
                     ["conditions"]["conditions"])
            self.assertTrue(any("author" in str(c.get("leftValue", ""))
                                for c in conds), name)
            gate = tool._find(patched, "can_ai_1")
            self.assertEqual(gate.get("onError"), "continueRegularOutput", name)
            self.assertEqual(gate.get("maxTries"), 2, name)
            self.assertEqual(tool.validate(patched), [], name)

    def test_other_nodes_untouched(self):
        wf = load("johnny")
        patched, _ = tool.patch_workflow(wf)
        for name in ("查会话是否为空", "更新姓名", "判断表情"):
            self.assertEqual(
                json.dumps(tool._find(wf, name), sort_keys=True),
                json.dumps(tool._find(patched, name), sort_keys=True), name)
        # 关闭该客户AI 只增加 author 参数，其余不变
        before = tool._find(wf, tool.CLOSE_NODE)
        after = tool._find(patched, tool.CLOSE_NODE)
        self.assertEqual(before["parameters"]["url"], after["parameters"]["url"])
        params = {p["name"] for p in
                  after["parameters"]["queryParameters"]["parameters"]}
        self.assertIn("author", params)

    def test_idempotent(self):
        wf = load("ethan")
        once, _ = tool.patch_workflow(wf)
        twice, log = tool.patch_workflow(once)
        self.assertEqual(json.dumps(once, sort_keys=True),
                         json.dumps(twice, sort_keys=True))
        self.assertEqual(log, [])

    def test_input_not_mutated(self):
        wf = load("flori")
        snap = json.dumps(wf, sort_keys=True)
        tool.patch_workflow(wf)
        self.assertEqual(json.dumps(wf, sort_keys=True), snap)

    def test_missing_node_is_noop(self):
        wf = load("elian")
        wf["nodes"] = [n for n in wf["nodes"] if n["name"] != tool.NODE]
        patched, log = tool.patch_workflow(wf)
        self.assertEqual(len(patched["nodes"]), len(wf["nodes"]))
        self.assertTrue(any("跳过" in x for x in log))


if __name__ == "__main__":
    unittest.main()
