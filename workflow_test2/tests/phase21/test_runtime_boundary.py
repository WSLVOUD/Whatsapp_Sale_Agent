"""Phase 21 第四批：6003 Agent Runtime 边界与兼容门面测试（离线）。

覆盖计划 §7.3 / §11.2 规则 D：

* 兼容门面不再使用 ``import *``；
* ``agent_runtime`` 用 ``__all__`` 明确公开面；
* Service 层不得在模块级依赖 API（函数内依赖只允许既有基线）；
* API 层优先从 ``agent_runtime`` 导入，而不是绕回门面。
"""
import ast
import os
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))

_API_DIR = os.path.join(_SERVICE, "api")
_SERVICES_DIR = os.path.join(_SERVICE, "services")
_RUNTIME_INIT = os.path.join(_SERVICE, "agent_runtime", "__init__.py")

# 允许保留的函数内 api 依赖（既有，只允许减少）
# Phase 22：company_research 已迁到 services，Service/Agent → API 依赖清零。
KNOWN_LAZY_API_EDGES = set()


def _parse(path):
    with open(path, encoding="utf-8") as f:
        return ast.parse(f.read())


def _py_files(root):
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in sorted(names):
            if name.endswith(".py"):
                yield os.path.join(base, name)


def _rel(path):
    return os.path.relpath(path, _SERVICE).replace("\\", "/")


def _service_api_edges():
    edges = set()
    for path in _py_files(_SERVICES_DIR):
        tree = _parse(path)
        for node in ast.walk(tree):
            mods = []
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods = [node.module]
            for mod in mods:
                if mod.split(".")[0] == "api":
                    edges.add((_rel(path), mod))
    return edges


class TestNoStarImports(unittest.TestCase):
    def test_facades_have_no_star_import(self):
        offenders = []
        for path in _py_files(_API_DIR):
            tree = _parse(path)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    if any(alias.name == "*" for alias in node.names):
                        offenders.append(f"{_rel(path)}:{node.lineno}")
        self.assertEqual(offenders, [], f"仍存在 import *: {offenders}")

    def test_runtime_init_has_explicit_all(self):
        tree = _parse(_RUNTIME_INIT)
        all_values = []
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "__all__":
                        all_values = [n.value for n in node.value.elts]
        self.assertTrue(all_values, "agent_runtime.__all__ 未定义")
        self.assertNotIn("_POST_DEAL_ADV", all_values,
                         "私有缓存对象不应出现在 __all__")
        self.assertIn("impl_call_sales", all_values)

    def test_agent_runtime_facade_has_no_star_and_keeps_names(self):
        path = os.path.join(_API_DIR, "agent_runtime.py")
        src = open(path, encoding="utf-8").read()
        tree = ast.parse(src)
        stars = [n.lineno for n in ast.walk(tree)
                 if isinstance(n, ast.ImportFrom)
                 and any(a.name == "*" for a in n.names)]
        self.assertEqual(stars, [], "兼容门面仍使用 import *")
        for name in ("impl_call_sales", "SalesRequest", "pick_agent_by_state"):
            self.assertIn(name, src)

    def test_myteam_uses_runtime_package(self):
        src = open(os.path.join(_API_DIR, "myteam.py"), encoding="utf-8").read()
        self.assertIn("from agent_runtime import", src)
        self.assertNotIn("from api.agent_runtime import", src)


class TestServiceApiDependencyBaseline(unittest.TestCase):
    def test_module_level_service_api_imports_are_empty(self):
        offenders = []
        for path in _py_files(_SERVICES_DIR):
            tree = _parse(path)
            for node in tree.body:  # 仅模块顶层
                mods = []
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    mods = [node.module]
                for mod in mods:
                    if mod.split(".")[0] == "api":
                        offenders.append(f"{_rel(path)}:{node.lineno}:{mod}")
        self.assertEqual(offenders, [], f"Service 模块级依赖 API: {offenders}")

    def test_lazy_service_api_edges_do_not_grow(self):
        current = _service_api_edges()
        added = sorted(current - KNOWN_LAZY_API_EDGES)
        self.assertEqual(added, [], f"Service 新增 API 依赖: {added}")

    def test_known_edges_are_not_stale(self):
        current = _service_api_edges()
        stale = sorted(KNOWN_LAZY_API_EDGES - current)
        self.assertEqual(stale, [], f"基线中的依赖已移除，请更新基线: {stale}")


if __name__ == "__main__":
    unittest.main()
