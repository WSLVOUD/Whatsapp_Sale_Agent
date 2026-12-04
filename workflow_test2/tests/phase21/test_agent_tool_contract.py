"""Phase 21 · 6003 Agent Tool 名称与参数契约（离线）。

计划 §11.4 要求「Agent Tool 名称和参数不变」。本测试锁定
`agents_tools/sale_tool.py` 中所有 `@function_tool` 的工具名与参数顺序。

变更工具契约会直接影响 LLM 的 tool call，属于业务行为变更；
必须单独授权并同步 Prompt，不允许在重构中顺手改。
"""
import ast
import json
import os
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
_TOOL_FILES = (
    os.path.join(_SERVICE, "agents_tools", "sale_tool.py"),
    os.path.join(_SERVICE, "agents_tools", "sale_actions.py"),
    os.path.join(_SERVICE, "agents_tools", "knowledge_tools.py"),
    os.path.join(_SERVICE, "agents_tools", "video_tools.py"),
    os.path.join(_SERVICE, "agents_tools", "brochure_tools.py"),
    os.path.join(_SERVICE, "agents_tools", "pdf_tools.py"),
    os.path.join(_SERVICE, "agents_tools", "product_tools.py"),
    os.path.join(_SERVICE, "agents_tools", "research_tools.py"),
    os.path.join(_SERVICE, "agents_tools", "testimonial_tools.py"),
)
_SNAPSHOT = os.path.join(_HERE, "agent_tool_contract.json")


def _is_function_tool(dec):
    if isinstance(dec, ast.Name):
        return dec.id == "function_tool"
    if isinstance(dec, ast.Call):
        fn = dec.func
        return getattr(fn, "id", "") == "function_tool" or \
            getattr(fn, "attr", "") == "function_tool"
    return False


def _tools():
    out = {}
    for path in _TOOL_FILES:
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if any(_is_function_tool(d) for d in node.decorator_list):
                out[node.name] = [a.arg for a in node.args.args]
    return out


class TestAgentToolContract(unittest.TestCase):
    def test_tools_match_snapshot(self):
        with open(_SNAPSHOT, encoding="utf-8") as f:
            expected = json.load(f)
        current = _tools()
        self.assertEqual(sorted(current), sorted(expected),
                         "Agent Tool 名称集合发生变化")
        for name, args in expected.items():
            self.assertEqual(current.get(name), args,
                             f"Agent Tool 参数发生变化: {name}")

    def test_no_duplicate_tool_names(self):
        names = _tools()
        self.assertEqual(len(names), len(set(names)))


if __name__ == "__main__":
    unittest.main()
