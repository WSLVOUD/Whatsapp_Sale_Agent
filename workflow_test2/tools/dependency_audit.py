"""跨模块依赖审计（Phase 6 · Batch 6）。

扫描 6003 内部 import，构建模块图并检测循环依赖。
用法：python tools/dependency_audit.py [--json]
"""
import argparse
import ast
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
DIRS = ["api", "services", "clients", "agents_team", "agents_tools", "dbmysql"]


def module_name(path: pathlib.Path) -> str:
    rel = path.relative_to(ROOT).with_suffix("")
    return ".".join(rel.parts)


def scan():
    graph = {}
    for d in DIRS:
        base = ROOT / d
        if not base.exists():
            continue
        for p in base.rglob("*.py"):
            if "__pycache__" in p.parts:
                continue
            mod = module_name(p)
            try:
                tree = ast.parse(p.read_text(encoding="utf-8"))
            except SyntaxError:
                continue
            deps = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    if node.level:
                        continue
                    target = node.module or ""
                elif isinstance(node, ast.Import):
                    for a in node.names:
                        if a.name.startswith(tuple(DIRS + ["integrations"])):
                            deps.add(a.name)
                    continue
                else:
                    continue
                if target.startswith(tuple(DIRS + ["integrations"])):
                    deps.add(target)
            graph[mod] = sorted(deps)
    return graph


def find_cycles(graph):
    index = {}
    low = {}
    stack = []
    on_stack = set()
    cycles = []
    counter = [0]

    def strongconnect(v):
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on_stack.add(v)
        for w in graph.get(v, []):
            if w not in graph:
                continue
            if w not in index:
                strongconnect(w)
                low[v] = min(low[v], low[w])
            elif w in on_stack:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop()
                on_stack.discard(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                cycles.append(sorted(comp))
        return

    sys.setrecursionlimit(10000)
    for v in list(graph):
        if v not in index:
            strongconnect(v)
    return cycles


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    graph = scan()
    cycles = find_cycles(graph)
    if args.json:
        print(json.dumps({"modules": graph, "cycles": cycles}, ensure_ascii=False, indent=2))
    else:
        print(f"modules: {len(graph)}")
        print(f"cycles: {len(cycles)}")
        for c in cycles:
            print("  CYCLE:", " <-> ".join(c))
    return 1 if cycles else 0


if __name__ == "__main__":
    raise SystemExit(main())
