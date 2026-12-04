"""Phase 26 · CP26-2 DB 依赖/CRM 直写边界检查。"""
import ast
import os
import re
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SERVICE = os.path.dirname(os.path.dirname(_HERE))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

_DB = os.path.join(_SERVICE, "dbmysql")
_CRM_WRITE = re.compile(
    r"\b(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+"
    r"(customers|new_client|customer_contacts|customer_contact_states|"
    r"client_infos|sales_record|highseas)\b", re.IGNORECASE)


def _module_name(path, root):
    rel = os.path.relpath(path, root).replace(os.sep, ".")
    return rel[:-3] if rel.endswith(".py") else rel


def _imports_from(path, package_root):
    tree = ast.parse(open(path, encoding="utf-8").read())
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
        elif isinstance(node, ast.Import):
            for a in node.names:
                out.add(a.name)
    return {m for m in out if m.startswith("dbmysql")}


class TestDbCycles(unittest.TestCase):
    def test_no_import_cycles_in_dbmysql(self):
        graph = {}
        for dirpath, _, files in os.walk(_DB):
            for f in files:
                if not f.endswith(".py"):
                    continue
                path = os.path.join(dirpath, f)
                name = _module_name(path, _SERVICE)
                graph[name] = _imports_from(path, _SERVICE)

        def reaches(start, target, seen):
            if start == target:
                return True
            if start in seen:
                return False
            seen.add(start)
            return any(reaches(n, target, seen)
                       for n in graph.get(start, ()) if n in graph)

        cycles = []
        for node in graph:
            for nxt in graph.get(node, ()):
                if nxt in graph and reaches(nxt, node, set()):
                    cycles.append((node, nxt))
        self.assertEqual(cycles, [], f"DB 循环依赖: {cycles[:5]}")


class TestCrmDirectWrites(unittest.TestCase):
    def test_no_direct_crm_writes_outside_repositories(self):
        hits = []
        for dirpath, _, files in os.walk(_SERVICE):
            if any(part in ("tests", "repositories", "__pycache__")
                   for part in dirpath.split(os.sep)):
                continue
            for f in files:
                if not f.endswith(".py"):
                    continue
                path = os.path.join(dirpath, f)
                text = open(path, encoding="utf-8").read()
                for m in _CRM_WRITE.finditer(text):
                    hits.append(f"{os.path.relpath(path, _SERVICE)}:{text[:m.start()].count(chr(10)) + 1}")
        self.assertEqual(hits, [], f"发现直接 CRM 写表: {hits[:10]}")


if __name__ == "__main__":
    unittest.main()
