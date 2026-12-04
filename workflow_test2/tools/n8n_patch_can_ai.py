"""为 n8n 工作流生成「AI 前置闸门」候选补丁（离线，不导入、不联网）。

用途：
    生产导出到手后，用它批量生成候选 JSON，再逐条人工复核 + 导入 + publish。
    手工改 7 条工作流容易漏节点、接错线；脚本只做确定性变换并做结构自检。

它做的事（每个 AI 调用节点一套）：
    1. 找到调用 AI 的 HTTP 节点（/client/ai、/ifp/sales、/agents/sales、/agents/doubao）
    2. 在它前面插入 `can_ai_<n>`（GET /client/can_ai）和 `if_can_ai_<n>`
    3. 把所有原本指向 AI 节点的连线改指到 can_ai
    4. can_ai → if；if 的 true 分支 → 原 AI 节点；false 分支悬空（不回复）
    5. 结构自检：节点/连线引用完整、JSON 可解析、节点数 +2/处

不做的事：
    * 不改 claim_msg（生产版本已与仓库不同，改错会破坏去重）
    * 不改发送节点（需按生产实际 outbox_send 形态处理）
    * 不写回输入文件

用法：
    python tools/n8n_patch_can_ai.py --input prod.json --output patched.json
    python tools/n8n_patch_can_ai.py --input prod.json --output out.json --dry-run

注意：生成的补丁**必须在生产导出上重跑**；仓库版 JSON 与生产不一致。
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
import uuid
from collections import Counter

# 判定为「调用 AI」的 URL 片段
AI_URL_MARKERS = ("/client/ai", "/ifp/sales", "/agents/sales", "/agents/doubao")

KNOWN_ACCOUNTS = (
    "elian.zhu", "ethan.dai", "flori.fan", "johnny", "sam",
    "elian", "ethan", "flori", "anna.yang", "jasper.xu",
)

CAN_AI_URL = "http://172.17.0.1:6001/client/can_ai"


def _new_id() -> str:
    return str(uuid.uuid4())


def _iter_params(obj):
    """递归遍历任意 JSON 结构。"""
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _iter_params(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _iter_params(v)
    elif isinstance(obj, str):
        yield obj


def find_ai_nodes(workflow: dict) -> list[dict]:
    """返回所有调用 AI 的节点。"""
    out = []
    for node in workflow.get("nodes", []):
        blob = json.dumps(node.get("parameters", {}), ensure_ascii=False)
        if any(m in blob for m in AI_URL_MARKERS):
            out.append(node)
    return out


def detect_recipient(workflow: dict) -> str:
    """推断业务员账号：优先已知账号的众数，否则复用工作流里已有的 recipient 表达式。"""
    text = json.dumps(workflow, ensure_ascii=False)
    counter = Counter()
    for acc in KNOWN_ACCOUNTS:
        n = len(re.findall(rf"(?<![A-Za-z0-9_.]){re.escape(acc)}(?![A-Za-z0-9_.])", text))
        if n:
            counter[acc] = n
    if counter:
        return counter.most_common(1)[0][0]
    # 没有写死账号（例如 Last Order 用 body.recipient 动态传入）
    return _find_recipient_param(workflow)


def _find_recipient_param(workflow: dict) -> str:
    def walk(obj):
        if isinstance(obj, dict):
            if obj.get("name") == "recipient" and isinstance(obj.get("value"), str):
                yield obj["value"]
            for v in obj.values():
                yield from walk(v)
        elif isinstance(obj, list):
            for v in obj:
                yield from walk(v)

    for value in walk(workflow):
        if value.strip() and "recipient" in value:
            return value
    return ""


def _phone_expression(workflow: dict) -> str:
    """按入口 payload 选择手机号字段，并带兜底。

    两种入口：
      * UltraMsg 直连 webhook：body.data.from
      * 6001 /client/ai 转发到 /webhook/ai：body.ChatID（没有 data 包装）

    用 `data?.from || ChatID` 同时覆盖两种形态。选错会得到空参数
    → can_ai 返回 422 → 工作流中断（Last Order 曾因此报错）。
    """
    names = {n.get("name") for n in workflow.get("nodes", [])}
    if "接收消息" in names:
        return ("={{ $('接收消息').item.json.body.data?.from "
                "|| $('接收消息').item.json.body.ChatID }}")
    return "={{ $json.body.data?.from || $json.body.ChatID }}"


def _position(node: dict, dx: int = -260) -> list:
    pos = node.get("position") or [0, 0]
    try:
        return [pos[0] + dx, pos[1]]
    except Exception:
        return [0, 0]


def _can_ai_node(name: str, phone_expr: str, recipient: str, pos: list) -> dict:
    params = [{"name": "phone_number", "value": phone_expr}]
    if recipient:
        params.append({"name": "recipient", "value": recipient})
    return {
        "parameters": {
            "url": CAN_AI_URL,
            "sendQuery": True,
            "queryParameters": {"parameters": params},
            "options": {"timeout": 5000},
        },
        "name": name,
        "type": "n8n-nodes-base.httpRequest",
        "typeVersion": 4.2,
        "position": pos,
        "id": _new_id(),
    }


def _if_node(name: str, pos: list) -> dict:
    return {
        "parameters": {
            "conditions": {
                "options": {"caseSensitive": True, "typeValidation": "strict", "version": 3},
                "conditions": [{
                    "id": _new_id(),
                    "leftValue": "={{ $json.allow }}",
                    "rightValue": "={{ true }}",
                    "operator": {"type": "boolean", "operation": "true", "singleValue": True},
                }],
                "combinator": "and",
            }
        },
        "name": name,
        "type": "n8n-nodes-base.if",
        "typeVersion": 2,
        "position": pos,
        "id": _new_id(),
    }


def _rewire_incoming(connections: dict, target: str, new_target: str) -> int:
    """把所有指向 target 的连线改成指向 new_target，返回改动条数。"""
    changed = 0
    for src, outs in connections.items():
        for branch in outs.get("main", []) or []:
            if not isinstance(branch, list):
                continue
            for edge in branch:
                if isinstance(edge, dict) and edge.get("node") == target:
                    edge["node"] = new_target
                    changed += 1
    return changed


def patch_workflow(workflow: dict) -> tuple[dict, list[str]]:
    """返回 (补丁后的工作流, 操作日志)。不修改入参。"""
    wf = copy.deepcopy(workflow)
    log: list[str] = []
    nodes = wf.setdefault("nodes", [])
    connections = wf.setdefault("connections", {})

    ai_nodes = find_ai_nodes(wf)
    if not ai_nodes:
        log.append("没有找到 AI 调用节点，未改动")
        return wf, log

    if any(str(n.get("name", "")).startswith("can_ai_") for n in nodes):
        log.append("已存在 can_ai_* 节点，判定为已打补丁，未改动")
        return wf, log

    phone_expr = _phone_expression(wf)
    recipient = detect_recipient(wf)
    log.append(f"推断 recipient={recipient!r}，phone={phone_expr}")

    for idx, ai in enumerate(ai_nodes, start=1):
        ai_name = ai.get("name")
        can_name = f"can_ai_{idx}"
        if_name = f"if_can_ai_{idx}"
        pos = _position(ai)

        nodes.append(_can_ai_node(can_name, phone_expr, recipient, pos))
        nodes.append(_if_node(if_name, [pos[0] + 130, pos[1]]))

        moved = _rewire_incoming(connections, ai_name, can_name)
        if moved == 0:
            log.append(f"[警告] {ai_name} 没有入边，插入的闸门不会被触发")
        connections[can_name] = {"main": [[{"node": if_name, "type": "main", "index": 0}]]}
        connections[if_name] = {"main": [
            [{"node": ai_name, "type": "main", "index": 0}],  # true
            [],                                               # false：不回复
        ]}
        log.append(f"{ai_name} → 前置 {can_name} → {if_name}（改线 {moved} 条）")

    return wf, log


def validate(workflow: dict) -> list[str]:
    """结构自检，返回问题列表（空表示通过）。"""
    problems = []
    names = [n.get("name") for n in workflow.get("nodes", [])]
    if len(names) != len(set(names)):
        problems.append("存在重名节点")
    known = set(names)
    for src, outs in workflow.get("connections", {}).items():
        if src not in known:
            problems.append(f"连线来源不存在: {src}")
        for branch in outs.get("main", []) or []:
            for edge in branch or []:
                if isinstance(edge, dict) and edge.get("node") not in known:
                    problems.append(f"{src} 指向不存在的节点: {edge.get('node')}")
    for n in workflow.get("nodes", []):
        if n.get("name", "").startswith("can_ai_"):
            q = n.get("parameters", {}).get("queryParameters", {}).get("parameters", [])
            keys = {p.get("name") for p in q}
            if "phone_number" not in keys:
                problems.append(f"{n.get('name')} 缺 phone_number 参数")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="生成 n8n AI 前置闸门候选补丁")
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--dry-run", action="store_true", help="只打印，不写文件")
    args = ap.parse_args(argv)

    with open(args.input, encoding="utf-8") as f:
        loaded = json.load(f)

    # `n8n export:workflow --id=...` 输出的是数组；仓库里的手导出是单对象。
    was_list = isinstance(loaded, list)
    if was_list:
        if len(loaded) != 1:
            print(f"  [FAIL] 期望数组里只有 1 个工作流，实际 {len(loaded)}")
            return 2
        wf = loaded[0]
    else:
        wf = loaded

    patched, log = patch_workflow(wf)
    problems = validate(patched)

    print(f"== {args.input}")
    for line in log:
        print("  " + line)
    if problems:
        print("  [FAIL] 结构自检:")
        for p in problems:
            print("    - " + p)
        return 2
    print("  [OK] 结构自检通过")

    if args.dry_run:
        print("  (dry-run，未写文件)")
        return 0

    payload = [patched] if was_list else patched
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"  已写出 {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
