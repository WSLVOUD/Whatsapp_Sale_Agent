"""离线测试：n8n「业务员主动发起」补丁（不导入、不联网）。"""
import importlib.util
import json
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve()
_ROOT = _HERE.parents[2]
_TOOL = _ROOT / "workflow_test2" / "tools" / "n8n_patch_human_initiated.py"
_WF = _ROOT / "backup" / "n8n_prod_export"

_spec = importlib.util.spec_from_file_location("n8n_patch_human_initiated", _TOOL)
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)

WITH_CHAIN = ["elian", "ethan", "flori", "johnny", "ifp_flow"]
WITHOUT_CHAIN = ["ifp_ai", "last_order"]


def load(name):
    d = json.loads((_WF / f"{name}.json").read_text(encoding="utf-8"))
    return d[0] if isinstance(d, list) else d


class TestPatch(unittest.TestCase):
    def test_patches_workflows_with_chain(self):
        for name in WITH_CHAIN:
            wf = load(name)
            before = len(wf["nodes"])
            patched, log = tool.patch_workflow(wf)
            self.assertEqual(len(patched["nodes"]), before, name)
            count = tool._find(patched, tool.NODE_COUNT)
            self.assertTrue(count["parameters"]["url"].endswith("/customer_msg_count"), name)
            params = {p["name"]: p["value"] for p in
                      count["parameters"]["queryParameters"]["parameters"]}
            # 必须是客户号码（message_create 里 to 才是客户），不是业务员自己的 from
            self.assertIn("data?.to", params["phone"], name)
            self.assertIn("ChatID", params["phone"], name)
            ifn = tool._find(patched, tool.NODE_IF)
            self.assertEqual(
                ifn["parameters"]["conditions"]["conditions"][0]["leftValue"],
                "={{ $json.count === 0 }}", name)
            close = tool._find(patched, tool.NODE_CLOSE)
            self.assertTrue(close["parameters"]["url"].endswith("/human_initiated"), name)
            self.assertEqual(tool.validate(patched), [], name)

    def test_skips_workflows_without_chain(self):
        for name in WITHOUT_CHAIN:
            wf = load(name)
            before = json.dumps(wf, sort_keys=True)
            patched, log = tool.patch_workflow(wf)
            self.assertEqual(json.dumps(patched, sort_keys=True), before, name)
            self.assertTrue(any("跳过" in x for x in log), name)

    def test_idempotent(self):
        wf = load("johnny")
        once, _ = tool.patch_workflow(wf)
        twice, log = tool.patch_workflow(once)
        self.assertEqual(json.dumps(once, sort_keys=True), json.dumps(twice, sort_keys=True))
        self.assertTrue(any("已是新版" in x for x in log))

    def test_input_not_mutated(self):
        wf = load("johnny")
        snapshot = json.dumps(wf, sort_keys=True)
        tool.patch_workflow(wf)
        self.assertEqual(json.dumps(wf, sort_keys=True), snapshot)


class TestValidate(unittest.TestCase):
    def test_detects_dangling_edge(self):
        wf = load("johnny")
        wf["connections"]["接收消息"]["main"][0][0]["node"] = "不存在的节点"
        self.assertTrue(any("不存在的节点" in p for p in tool.validate(wf)))

    def test_detects_unpatched_url(self):
        wf = load("johnny")
        tool.patch_workflow(wf)  # 返回新对象，原对象未变
        self.assertTrue(any("URL 未更新" in p for p in tool.validate(wf)))


if __name__ == "__main__":
    unittest.main()
