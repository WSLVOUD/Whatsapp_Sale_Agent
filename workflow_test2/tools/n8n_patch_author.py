"""n8n：给「存储自己发送」节点补 author 参数（离线补丁）。

目的：
    6001 用 `author` 区分「手机端人工发送」（author=设备 LID）与「API 发送」
    （author 为空，AI 或 CRM）。没有这个参数，人工消息无法可靠识别。

只改一个参数，不动结构；已存在则跳过（幂等）。
"""

from __future__ import annotations

import argparse
import copy
import json
import sys

NODE = "存储自己发送"
AUTHOR_EXPR = "={{ $('接收消息').item.json.body.data?.author || '' }}"
# 这个节点只处理己方发送，显式声明 from_me，6001 才能走 author 分支
FROM_ME_EXPR = "true"
CONDITION_NODE = "是否销售先发起"
CLOSE_NODE = "关闭该客户AI"
AUTHOR_CONDITION = ("={{ ($('接收消息').item.json.body.data?.author || '') !== '' }}")


def _find(wf: dict, name: str):
    for n in wf.get("nodes", []):
        if n.get("name") == name:
            return n
    return None


def _add_query_param(node: dict, name: str, value) -> bool:
    q = (node.get("parameters", {})
         .setdefault("queryParameters", {})
         .setdefault("parameters", []))
    if any(p.get("name") == name for p in q):
        return False
    q.append({"name": name, "value": value})
    return True


def patch_workflow(workflow: dict) -> tuple[dict, list[str]]:
    wf = copy.deepcopy(workflow)
    log = []

    node = _find(wf, NODE)
    if node:
        if _add_query_param(node, "author", AUTHOR_EXPR):
            log.append(f"{NODE} 增加 author 参数")
        if _add_query_param(node, "from_me", FROM_ME_EXPR):
            log.append(f"{NODE} 增加 from_me=true")
    else:
        log.append(f"没有「{NODE}」节点，跳过")

    # 自动问候/群发也走 API（author 为空），不能触发"人工发起"
    cond_node = _find(wf, CONDITION_NODE)
    if cond_node:
        conds = (cond_node.get("parameters", {})
                 .setdefault("conditions", {})
                 .setdefault("conditions", []))
        if not any("author" in str(c.get("leftValue", "")) for c in conds):
            conds.append({
                "id": "author-check",
                "leftValue": AUTHOR_CONDITION,
                "rightValue": "={{ true }}",
                "operator": {"type": "boolean", "operation": "true",
                             "singleValue": True},
            })
            log.append(f"{CONDITION_NODE} 增加 author 条件")

    close_node = _find(wf, CLOSE_NODE)
    if close_node and _add_query_param(close_node, "author", AUTHOR_EXPR):
        log.append(f"{CLOSE_NODE} 增加 author 参数")

    # 闸门节点容错：6001 抖动时不要整条流程报错（按拒绝处理，客户不回复但不丢流程）
    for n in wf.get("nodes", []):
        if str(n.get("name", "")).startswith("can_ai_"):
            if n.get("onError") != "continueRegularOutput":
                n["onError"] = "continueRegularOutput"
                n["retryOnFail"] = True
                n["maxTries"] = 2
                n["waitBetweenTries"] = 1000
                log.append(f"{n['name']} 增加重试与容错")

    return wf, log


def validate(wf: dict) -> list[str]:
    problems = []
    names = [n.get("name") for n in wf.get("nodes", [])]
    if len(names) != len(set(names)):
        problems.append("存在重名节点")
    known = set(names)
    for src, outs in wf.get("connections", {}).items():
        if src not in known:
            problems.append(f"连线来源不存在: {src}")
        for br in outs.get("main", []) or []:
            for e in br or []:
                if isinstance(e, dict) and e.get("node") not in known:
                    problems.append(f"{src} → 不存在的节点 {e.get('node')}")
    node = _find(wf, NODE)
    if node:
        q = node["parameters"].get("queryParameters", {}).get("parameters", [])
        names = {p.get("name") for p in q}
        if "author" not in names:
            problems.append("author 参数未加上")
        if "from_me" not in names:
            problems.append("from_me 参数未加上")

    cond_node = _find(wf, CONDITION_NODE)
    if cond_node:
        conds = (cond_node.get("parameters", {})
                 .get("conditions", {}).get("conditions", []))
        if not any("author" in str(c.get("leftValue", "")) for c in conds):
            problems.append("author 条件未加上")

    for n in wf.get("nodes", []):
        if str(n.get("name", "")).startswith("can_ai_"):
            if n.get("onError") != "continueRegularOutput":
                problems.append(f"{n['name']} 未设置 onError")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    with open(args.input, encoding="utf-8") as f:
        loaded = json.load(f)
    was_list = isinstance(loaded, list)
    wf = loaded[0] if was_list else loaded
    if was_list and len(loaded) != 1:
        print("  [FAIL] 数组应只含 1 个工作流")
        return 2

    patched, log = patch_workflow(wf)
    problems = validate(patched)
    print(f"== {args.input}")
    for line in log:
        print("  " + line)
    if problems:
        for p in problems:
            print("  [FAIL] " + p)
        return 2
    print("  [OK] 结构自检通过")
    if args.dry_run:
        return 0
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump([patched] if was_list else patched, f,
                  ensure_ascii=False, indent=2)
    print("  已写出 " + args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
