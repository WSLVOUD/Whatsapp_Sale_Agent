"""阶段七：n8n 补丁生成器的离线测试（不导入 n8n、不改生产）。"""
import copy
import importlib.util
import json
import os
import sys
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve()
_ROOT = _HERE.parents[2]
_TOOL = _ROOT / "workflow_test2" / "tools" / "n8n_patch_can_ai.py"
_WF_DIR = _ROOT / "tests" / "fixtures" / "n8n_unpatched"

_spec = importlib.util.spec_from_file_location("n8n_patch_can_ai", _TOOL)
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)

WORKFLOWS = [
    "Elian Auto Fixed.json",
    "Ethan Auto Fixed.json",
    "Flori Auto fixed.json",
    "Johnny Auto Fixed.json",
    "IFP-sam-AI客服.json",
    "IFP-sam-业务流程.json",
    "Last Order fixed.json",
]


def load(name):
    return json.loads((_WF_DIR / name).read_text(encoding="utf-8"))


class TestFindAiNodes(unittest.TestCase):
    def test_each_workflow_has_ai_nodes(self):
        for name in WORKFLOWS:
            wf = load(name)
            self.assertGreaterEqual(len(tool.find_ai_nodes(wf)), 1, name)

    def test_last_order_has_two(self):
        self.assertEqual(len(tool.find_ai_nodes(load("Last Order fixed.json"))), 2)


class TestPatchStructure(unittest.TestCase):
    def test_adds_two_nodes_per_ai_call(self):
        for name in WORKFLOWS:
            wf = load(name)
            before = len(wf["nodes"])
            ai_count = len(tool.find_ai_nodes(wf))
            patched, _ = tool.patch_workflow(wf)
            self.assertEqual(len(patched["nodes"]), before + ai_count * 2, name)
            self.assertEqual(tool.validate(patched), [], name)

    def test_can_ai_node_has_params(self):
        wf = load("Johnny Auto Fixed.json")
        patched, _ = tool.patch_workflow(wf)
        can = [n for n in patched["nodes"] if n["name"].startswith("can_ai_")]
        self.assertTrue(can)
        for n in can:
            params = {p["name"]: p["value"] for p in
                      n["parameters"]["queryParameters"]["parameters"]}
            self.assertIn("phone_number", params)
            self.assertEqual(params["recipient"], "johnny")

    def test_phone_expression_has_chatid_fallback(self):
        """6001 /webhook/ai 的内部 payload 没有 data.from，必须有 ChatID 兜底。"""
        patched, _ = tool.patch_workflow(load("Last Order fixed.json"))
        can = [n for n in patched["nodes"] if n["name"].startswith("can_ai_")][0]
        params = {p["name"]: p["value"] for p in
                  can["parameters"]["queryParameters"]["parameters"]}
        self.assertIn("ChatID", params["phone_number"])

    def test_dynamic_recipient_reused(self):
        """Last Order 没有写死账号，应复用 body.recipient 表达式。"""
        patched, _ = tool.patch_workflow(load("Last Order fixed.json"))
        can = [n for n in patched["nodes"] if n["name"].startswith("can_ai_")][0]
        params = {p["name"]: p["value"] for p in
                  can["parameters"]["queryParameters"]["parameters"]}
        self.assertIn("body.recipient", params["recipient"])

    def test_ai_node_now_preceded_by_gate(self):
        wf = load("Ethan Auto Fixed.json")
        patched, _ = tool.patch_workflow(wf)
        conns = patched["connections"]
        for i, ai in enumerate(tool.find_ai_nodes(patched), start=1):
            gate = f"if_can_ai_{i}"
            self.assertIn(gate, conns)
            self.assertEqual(conns[gate]["main"][0][0]["node"], ai["name"])
            self.assertEqual(conns[gate]["main"][1], [], "false 分支必须悬空")

    def test_all_edges_reference_existing_nodes(self):
        for name in WORKFLOWS:
            patched, _ = tool.patch_workflow(load(name))
            self.assertEqual(tool.validate(patched), [], name)

    def test_input_is_not_mutated(self):
        wf = load("Flori Auto fixed.json")
        snapshot = copy.deepcopy(wf)
        tool.patch_workflow(wf)
        self.assertEqual(wf, snapshot)


class TestIdempotency(unittest.TestCase):
    def test_second_patch_is_noop(self):
        wf = load("Johnny Auto Fixed.json")
        once, _ = tool.patch_workflow(wf)
        twice, log = tool.patch_workflow(once)
        self.assertEqual(len(once["nodes"]), len(twice["nodes"]))
        self.assertTrue(any("已打补丁" in x for x in log))


class TestValidate(unittest.TestCase):
    def test_detects_dangling_edge(self):
        wf = load("Johnny Auto Fixed.json")
        wf["connections"]["接收消息"]["main"][0][0]["node"] = "不存在的节点"
        problems = tool.validate(wf)
        self.assertTrue(any("不存在的节点" in p for p in problems))

    def test_detects_missing_phone_param(self):
        wf = load("Johnny Auto Fixed.json")
        patched, _ = tool.patch_workflow(wf)
        can = [n for n in patched["nodes"] if n["name"].startswith("can_ai_")][0]
        can["parameters"]["queryParameters"]["parameters"] = []
        self.assertTrue(tool.validate(patched))


class TestExportWrappers(unittest.TestCase):
    """n8n export --id 输出数组，仓库手导出是单对象，两种都要支持。"""

    def test_list_wrapped_export(self):
        import tempfile
        wf = load("Johnny Auto Fixed.json")
        with tempfile.TemporaryDirectory() as d:
            inp = os.path.join(d, "in.json")
            out = os.path.join(d, "out.json")
            with open(inp, "w", encoding="utf-8") as f:
                json.dump([wf], f, ensure_ascii=False)
            rc = tool.main(["--input", inp, "--output", out])
            self.assertEqual(rc, 0)
            with open(out, encoding="utf-8") as f:
                data = json.load(f)
            self.assertIsInstance(data, list)
            self.assertEqual(len(data), 1)
            self.assertTrue(any(n["name"] == "can_ai_1" for n in data[0]["nodes"]))

    def test_multi_item_list_rejected(self):
        import tempfile
        wf = load("Johnny Auto Fixed.json")
        with tempfile.TemporaryDirectory() as d:
            inp = os.path.join(d, "in.json")
            out = os.path.join(d, "out.json")
            with open(inp, "w", encoding="utf-8") as f:
                json.dump([wf, wf], f, ensure_ascii=False)
            self.assertEqual(tool.main(["--input", inp, "--output", out]), 2)


if __name__ == "__main__":
    unittest.main()
