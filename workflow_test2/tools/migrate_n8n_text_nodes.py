"""把 n8n 导出里的 UltraMsg 文本直发节点迁移到后端 Outbox 入口（只生成副本）。

安全约束：
  * 绝不修改 `n8n_workflow/*.json` 原文件；
  * 迁移结果写到 `n8n_workflow/migrated/<原名>.json`，供人工 diff / 导入；
  * 只处理 `/messages/chat`（文本）；媒体节点保持原样并打印提示；
  * 生产 n8n 的导入/激活必须经明确授权。

迁移映射：
    POST https://api.ultramsg.com/{instance}/messages/chat
      body: token, to, body
    ->
    POST http://127.0.0.1:6003/agents/outbox_send
      form: instance, to, text, source=n8n
    （后端负责：稳定幂等键、Outbox 落库、accepted/unknown 分类）
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WF_DIR = os.path.join(os.path.dirname(ROOT), "n8n_workflow")
# 放在 docs 下：n8n_workflow/ 目录带只读 ACL，且原文件必须保持不动
OUT_DIR = os.path.join(os.path.dirname(ROOT), "docs", "n8n_migrated")
TARGET_URL = "http://127.0.0.1:6003/agents/outbox_send"
MEDIA_TARGET_URL = "http://127.0.0.1:6003/agents/outbox_media"


def _param(params: list, name: str) -> str:
    for p in params or []:
        if str(p.get("name") or "") == name:
            return str(p.get("value") or "")
    return ""


def migrate_node(node: dict) -> dict:
    """返回迁移后的节点副本；不修改入参。"""
    new = copy.deepcopy(node)
    p = new.setdefault("parameters", {})
    url = str(p.get("url") or "")
    m = re.search(r"ultramsg\.com/(.*?)/messages/chat", url)
    if not m:
        return new

    instance_expr = m.group(1).strip()
    old_params = ((p.get("bodyParameters") or {}).get("parameters")) or []
    to_val = _param(old_params, "to")
    body_val = _param(old_params, "body")

    p["method"] = "POST"
    p["url"] = TARGET_URL
    p["sendHeaders"] = True
    p["headerParameters"] = {"parameters": [
        {"name": "Content-Type", "value": "application/x-www-form-urlencoded"}]}
    p["sendBody"] = True
    p["bodyParameters"] = {"parameters": [
        {"name": "instance",
         "value": instance_expr if instance_expr.startswith("=") else "=" + instance_expr},
        {"name": "to", "value": to_val},
        {"name": "text", "value": body_val},
        {"name": "source", "value": "n8n"},
    ]}
    p["options"] = {}
    return new


def migrate_media_node(node: dict) -> dict:
    """把 /messages/image|video|document 节点迁到 /agents/outbox_media。"""
    new = copy.deepcopy(node)
    p = new.setdefault("parameters", {})
    url = str(p.get("url") or "")
    m = re.search(r"ultramsg\.com/(.*?)/messages/(image|video|document)", url)
    if not m:
        return new
    instance_expr, kind = m.group(1).strip(), m.group(2)
    old_params = ((p.get("bodyParameters") or {}).get("parameters")) or []
    to_val = _param(old_params, "to")
    media_val = _param(old_params, kind)
    filename = _param(old_params, "filename")
    caption = _param(old_params, "caption")
    p["method"] = "POST"
    p["url"] = MEDIA_TARGET_URL
    p["sendHeaders"] = True
    p["headerParameters"] = {"parameters": [
        {"name": "Content-Type", "value": "application/x-www-form-urlencoded"}]}
    p["sendBody"] = True
    p["bodyParameters"] = {"parameters": [
        {"name": "instance",
         "value": instance_expr if instance_expr.startswith("=") else "=" + instance_expr},
        {"name": "to", "value": to_val},
        {"name": "message_type", "value": kind},
        {"name": "media_url", "value": media_val},
        {"name": "filename", "value": filename},
        {"name": "caption", "value": caption},
    ]}
    p["options"] = {}
    return new


def migrate_claim_node(node: dict) -> dict:
    """给 claim_msg 节点补 from_me / event_type 参数。

    服务端据此拒绝己方 echo 与 ack 事件；不传则退回旧行为。
    """
    new = copy.deepcopy(node)
    p = new.setdefault("parameters", {})
    qp = p.setdefault("queryParameters", {})
    params = qp.setdefault("parameters", [])
    names = {str(x.get("name") or "") for x in params}
    if "from_me" not in names:
        params.append({
            "name": "from_me",
            "value": "={{ ($json.body.data && $json.body.data.fromMe === true) "
                     "? 'true' : 'false' }}",
        })
    if "event_type" not in names:
        params.append({
            "name": "event_type",
            "value": "={{ ($json.body.event_type || $json.body.type || '') }}",
        })
    return new


def migrate_claim_nodes(data: dict) -> tuple[dict, list]:
    out = copy.deepcopy(data)
    migrated = []
    nodes = []
    for node in out.get("nodes") or []:
        url = str((node.get("parameters") or {}).get("url") or "")
        if "httpRequest" in str(node.get("type") or "") and "/db/claim_msg" in url:
            nodes.append(migrate_claim_node(node))
            migrated.append(node.get("name") or "")
        else:
            nodes.append(node)
    out["nodes"] = nodes
    return out, migrated


def migrate_workflow(data: dict) -> tuple[dict, list]:
    out = copy.deepcopy(data)
    migrated = []
    nodes = []
    for node in out.get("nodes") or []:
        url = str((node.get("parameters") or {}).get("url") or "")
        if "httpRequest" in str(node.get("type") or "") and "/messages/chat" in url \
                and "ultramsg.com" in url:
            nodes.append(migrate_node(node))
            migrated.append(node.get("name") or "")
        else:
            nodes.append(node)
    out["nodes"] = nodes
    return out, migrated


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=WF_DIR)
    ap.add_argument("--out", default=OUT_DIR)
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    total = 0
    claims_total = 0
    for fn in sorted(os.listdir(args.dir)):
        if not fn.lower().endswith(".json"):
            continue
        path = os.path.join(args.dir, fn)
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        new_data, migrated = migrate_workflow(data)
        new_data, claim_migrated = migrate_claim_nodes(new_data)
        if not migrated and not claim_migrated:
            continue
        out_path = os.path.join(args.out, fn)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(new_data, f, ensure_ascii=False, indent=2)
        total += len(migrated)
        claims_total += len(claim_migrated)
        print(f"{fn}: 文本节点 {len(migrated)}，claim 节点 {len(claim_migrated)} -> {out_path}")
        for name in migrated:
            print(f"   - 发送: {name}")
        for name in claim_migrated:
            print(f"   - 认领: {name}")

    print(f"合计迁移 发送 {total} 个、claim {claims_total} 个（原文件未修改）")
    return 0 if (total or claims_total) else 1


if __name__ == "__main__":
    sys.exit(main())
