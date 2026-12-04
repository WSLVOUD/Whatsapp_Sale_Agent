"""Phase 21 · 6001 内部 CRM 写接口契约快照（离线）。

计划 §11.4 要求「6001 API 契约不变」。本测试锁定 `/internal/crm/*` 的
「HTTP 方法 + 路径」集合：新增/删除/改方法都会失败，提醒维护者同步 6003 `CrmClient`。

如果确实需要变更契约：先更新 6003 `clients/crm_client.py` 与调用方测试，
再更新本快照，不允许只改一侧。
"""
import ast
import json
import os
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
_API_FILE = os.path.join(_SERVICE, "api", "crm_internal_write.py")
_SNAPSHOT = os.path.join(_HERE, "crm_write_routes.json")


def _routes():
    with open(_API_FILE, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    out = set()
    for node in tree.body:
        if not isinstance(node, ast.AsyncFunctionDef):
            continue
        for dec in node.decorator_list:
            if (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
                    and dec.func.attr in ("get", "post", "put", "delete")
                    and dec.args and isinstance(dec.args[0], ast.Constant)):
                out.add(f"{dec.func.attr.upper()} {dec.args[0].value}")
    return out


class TestCrmWriteRouteContract(unittest.TestCase):
    def test_route_set_matches_snapshot(self):
        with open(_SNAPSHOT, encoding="utf-8") as f:
            expected = set(json.load(f))
        current = _routes()
        added = sorted(current - expected)
        removed = sorted(expected - current)
        self.assertEqual(added, [], f"新增未登记的 CRM 写端点: {added}")
        self.assertEqual(removed, [], f"契约快照中的端点已删除: {removed}")

    def test_all_routes_are_post(self):
        wrong = sorted(r for r in _routes() if not r.startswith("POST "))
        self.assertEqual(wrong, [], f"CRM 写端点应全部为 POST: {wrong}")


if __name__ == "__main__":
    unittest.main()
