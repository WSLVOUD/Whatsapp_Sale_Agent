"""扫描 n8n workflow 导出文件里的 UltraMsg 直发节点（只读）。

用途：Phase 5「n8n 直发节点逐个迁移」的清单工具。
  * 默认只输出报告，不修改任何 workflow 文件；
  * 生产 n8n 的修改必须经明确授权，并在 n8n 后台完成；
  * 迁移目标：文本节点改调 6003 `POST /agents/send`（统一发送出口），
    媒体节点改调 `POST /agents/outbox_send`（Phase 5 预留）。

用法：
    python tools/analyze_n8n_send_nodes.py
    python tools/analyze_n8n_send_nodes.py --write docs/n8n_send_nodes_report.md
退出码：发现直发节点返回 1（可当 CI/发布门禁）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WF_DIR = os.path.join(os.path.dirname(ROOT), "n8n_workflow")


def classify_url(url: str) -> str:
    u = str(url or "").lower()
    if "ultramsg.com" not in u:
        return ""
    if "/messages/chat" in u:
        return "text"
    if "/messages/video" in u:
        return "video"
    if "/messages/image" in u:
        return "image"
    if "/messages/document" in u:
        return "document"
    if "/media/upload" in u:
        return "upload"
    if "/messages/contact" in u:
        return "contact"
    return "other"


def _node_url(node: dict) -> str:
    p = node.get("parameters") or {}
    for key in ("url", "requestUri"):
        v = p.get(key)
        if isinstance(v, str) and v:
            return v
    return ""


def scan_file(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    name = data.get("name") or os.path.basename(path)
    hits = []
    for node in data.get("nodes") or []:
        if "httpRequest" not in str(node.get("type") or ""):
            continue
        url = _node_url(node)
        kind = classify_url(url)
        if not kind:
            continue
        p = node.get("parameters") or {}
        hits.append({
            "workflow": name,
            "active": bool(data.get("active")),
            "node": node.get("name") or "",
            "kind": kind,
            "method": str(p.get("method") or "POST").upper(),
            "url": url,
            "has_body": bool(p.get("jsonBody") or p.get("bodyParameters")),
            "on_error": str(node.get("onError") or "stopWorkflow"),
            "target": ("POST /agents/send" if kind == "text"
                       else "POST /agents/outbox_send"),
        })
    return {"workflow": name, "active": bool(data.get("active")),
            "file": os.path.basename(path), "hits": hits}


def render(rows: list) -> str:
    lines = [
        "# n8n UltraMsg 直发节点清单（只读扫描）",
        "",
        "> 由 `tools/analyze_n8n_send_nodes.py` 生成。生产修改需授权后在 n8n 后台完成。",
        "",
        "| Workflow | Active | 节点 | 类型 | 方法 | 迁移目标 | onError |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            "| {workflow} | {active} | {node} | {kind} | {method} | {target} | {on_error} |"
            .format(**r))
    lines += ["", f"合计：{len(rows)} 个直发节点。", ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", default="", help="把 Markdown 报告写到指定路径")
    ap.add_argument("--dir", default=WF_DIR)
    args = ap.parse_args()

    files = sorted(
        os.path.join(args.dir, f) for f in os.listdir(args.dir)
        if f.lower().endswith(".json"))
    if not files:
        print("没有找到 workflow JSON")
        return 2

    rows, workflows = [], []
    for path in files:
        try:
            info = scan_file(path)
        except Exception as e:
            print(f"[skip] {os.path.basename(path)}: {type(e).__name__}: {e}")
            continue
        workflows.append(info)
        rows.extend(info["hits"])

    for w in workflows:
        print(f"{w['file']}: active={w['active']} 直发节点={len(w['hits'])}")
    print(render(rows))

    if args.write:
        os.makedirs(os.path.dirname(os.path.abspath(args.write)), exist_ok=True)
        with open(args.write, "w", encoding="utf-8") as f:
            f.write(render(rows))
        print(f"报告已写入 {args.write}")

    return 1 if rows else 0


if __name__ == "__main__":
    sys.exit(main())
