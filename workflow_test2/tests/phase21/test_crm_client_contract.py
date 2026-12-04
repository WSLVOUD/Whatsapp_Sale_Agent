"""Phase 21 · 6003 CrmClient ↔ 6001 内部接口契约测试（离线）。

计划 §6.3：6003 通过 `CrmClient` 调用的 6001 接口必须保持
URL、HTTP 方法不变。本测试直接解析两侧源码：

* 6003 `clients/crm_client.py` 中所有 `_request("METHOD", "/internal/crm/...")`；
* 6001 `api/*.py` 中所有 `APIRouter(prefix=...)` + 路由装饰器。

断言：客户端调用的每个 (方法, 路径) 在 6001 侧都存在。
新增/改名 6001 端点而忘记同步 6003 时，本测试会失败。
"""
import ast
import os
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE_6003 = os.path.dirname(os.path.dirname(_HERE))
_ROOT = os.path.dirname(_SERVICE_6003)
_SERVICE_6001 = os.path.join(_ROOT, "whatsapp_ai_V2")
_CLIENT = os.path.join(_SERVICE_6003, "clients", "crm_client.py")
_API_DIR = os.path.join(_SERVICE_6001, "api")

_METHODS = ("get", "post", "put", "delete")


def _client_calls():
    with open(_CLIENT, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if not (isinstance(fn, ast.Attribute) and fn.attr == "_request"):
            continue
        if len(node.args) < 2:
            continue
        method, path = node.args[0], node.args[1]
        if isinstance(method, ast.Constant) and isinstance(path, ast.Constant):
            out.add((str(method.value).upper(), str(path.value)))
    return out


def _server_routes():
    out = set()
    for name in os.listdir(_API_DIR):
        if not name.endswith(".py"):
            continue
        with open(os.path.join(_API_DIR, name), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        prefixes = {}
        for node in tree.body:
            if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                    and getattr(node.value.func, "id", "") == "APIRouter"):
                for kw in node.value.keywords:
                    if kw.arg == "prefix" and isinstance(kw.value, ast.Constant):
                        prefixes[node.targets[0].id] = kw.value.value
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if not (isinstance(dec, ast.Call)
                        and isinstance(dec.func, ast.Attribute)
                        and dec.func.attr in _METHODS
                        and dec.args and isinstance(dec.args[0], ast.Constant)):
                    continue
                prefix = prefixes.get(getattr(dec.func.value, "id", ""), "")
                out.add((dec.func.attr.upper(), prefix + dec.args[0].value))
    return out


class TestCrmClientContract(unittest.TestCase):
    def test_all_client_calls_exist_on_server(self):
        calls = _client_calls()
        routes = _server_routes()
        self.assertTrue(calls, "未解析到 CrmClient 的 _request 调用")
        missing = sorted(calls - routes)
        self.assertEqual(missing, [],
                         f"6003 调用了 6001 不存在/方法不匹配的接口: {missing}")

    def test_client_only_targets_known_prefixes(self):
        # /client/* 是 Phase 13 前的历史接口，CrmClient 仍保留 4 个兼容调用；
        # 新增调用只允许落在 /internal/crm/ 下。
        allowed = ("/internal/crm/", "/client/")
        bad = sorted(p for _, p in _client_calls()
                     if not p.startswith(allowed))
        self.assertEqual(bad, [], f"CrmClient 调用了未知前缀接口: {bad}")

    def test_core_read_and_write_calls_present(self):
        calls = _client_calls()
        for method, path in (
                ("GET", "/internal/crm/health"),
                ("POST", "/internal/crm/state"),
                ("POST", "/internal/crm/customer_state_multi"),
                ("POST", "/internal/crm/customer_create"),
                ("POST", "/internal/crm/transfer"),
                ("POST", "/internal/crm/takeover")):
            self.assertIn((method, path), calls, f"CrmClient 缺少核心调用: {method} {path}")


if __name__ == "__main__":
    unittest.main()
