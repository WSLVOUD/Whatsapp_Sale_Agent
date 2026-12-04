"""Phase 25 · CP3 回归：Repository 不得反向依赖 caozuo。"""
import ast
import os
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
_REPO = os.path.join(_SERVICE, "dbmysql", "repositories")


def _imports_caozuo(path):
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module == "dbmysql.caozuo":
                return True
            if node.module == "dbmysql" and any(a.name == "caozuo" for a in node.names):
                return True
        elif isinstance(node, ast.Import):
            if any(a.name == "dbmysql.caozuo" for a in node.names):
                return True
    return False


class TestRepositoryConnectionBoundary(unittest.TestCase):
    def test_no_repository_imports_caozuo(self):
        offenders = []
        for name in os.listdir(_REPO):
            if not name.endswith(".py"):
                continue
            if _imports_caozuo(os.path.join(_REPO, name)):
                offenders.append(name)
        self.assertEqual(offenders, [])

    def test_connection_and_state_helpers_exist(self):
        for rel in ("dbmysql/connection.py", "dbmysql/state_helpers.py"):
            self.assertTrue(os.path.exists(os.path.join(_SERVICE, rel)), rel)


if __name__ == "__main__":
    unittest.main()
