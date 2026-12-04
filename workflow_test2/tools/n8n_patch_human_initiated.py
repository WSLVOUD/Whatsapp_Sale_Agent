"""n8n：把「业务员主动发起」判断换成可靠的客户消息计数（离线补丁）。

背景（审查报告 §2.3）：
    原逻辑 `查会话是否为空 → 是否销售先发起` 查的是 conversations 是否有记录，
    但执行时销售消息刚刚写入同一张表，查出来永远非空 → 判断恒为 false，
    「业务员主动发起」保护从未生效。

新逻辑：
    GET /db/customer_msg_count?phone=&recipient=
        count == 0 且出现我方消息 → 业务员先发起
        count > 0                 → 客户先说过话，正常接待
    命中后调用 /client/human_initiated：关 AI + 写持久化接管标记。

只改三个节点的参数，不动结构：
    查会话是否为空   → URL /db/customer_msg_count + 参数
    是否销售先发起   → 条件 $json.count === 0
    关闭该客户AI     → URL /client/human_initiated

用法：
    python tools/n8n_patch_human_initiated.py --input prod.json --output out.json [--dry-run]
"""

from __future__ import annotations

import argparse
import copy
import json
import sys

COUNT_URL = "http://172.17.0.1:6001/db/customer_msg_count"
HUMAN_URL = "http://172.17.0.1:6001/client/human_initiated"
PHONE_EXPR = ("={{ $('接收消息').item.json.body.data?.to "
              "|| $('接收消息').item.json.body.ChatID }}")

NODE_COUNT = "查会话是否为空"
NODE_IF = "是否销售先发起"
NODE_CLOSE = "关闭该客户AI"


def _find(wf: dict, name: str):
    for n in wf.get("nodes", []):
        if n.get("name") == name:
            return n
    return None


def _recipient_from(node: dict) -> str:
    params = (node.get("parameters", {})
              .get("queryParameters", {})
              .get("parameters", []) or [])
    for p in params:
        if p.get("name") == "recipient":
            return p.get("value", "")
    return ""


def patch_workflow(workflow: dict) -> tuple[dict, list[str]]:
    wf = copy.deepcopy(workflow)
    log: list[str] = []

    count_node = _find(wf, NODE_COUNT)
    if not count_node:
        log.append("没有「查会话是否为空」节点，跳过（本条工作流无此逻辑）")
        return wf, log

    if COUNT_URL in json.dumps(count_node.get("parameters", {})):
        log.append("已是新版判断，跳过")
        return wf, log

    recipient = _recipient_from(count_node)
    count_node["parameters"] = {
        "url": COUNT_URL,
        "sendQuery": True,
        "queryParameters": {"parameters": [
            {"name": "phone", "value": PHONE_EXPR},
            {"name": "recipient", "value": recipient},
        ]},
        "options": {"timeout": 5000},
    }
    log.append(f"{NODE_COUNT} → {COUNT_URL} (recipient={recipient!r})")

    if_node = _find(wf, NODE_IF)
    if if_node:
        conds = (if_node.get("parameters", {})
                 .get("conditions", {}) or {})
        items = conds.get("conditions") or []
        if items:
            items[0]["leftValue"] = "={{ $json.count === 0 }}"
            items[0]["rightValue"] = "={{ true }}"
            items[0]["operator"] = {"type": "boolean", "operation": "true",
                                    "singleValue": True}
            conds["combinator"] = "and"
            if_node["parameters"]["conditions"] = conds
            log.append(f"{NODE_IF} → 条件改为 count === 0")
        else:
            log.append(f"[警告] {NODE_IF} 没有条件项，未修改")
    else:
        log.append(f"[警告] 找不到 {NODE_IF}，条件未改")

    close_node = _find(wf, NODE_CLOSE)
    if close_node:
        close_node["parameters"]["url"] = HUMAN_URL
        log.append(f"{NODE_CLOSE} → {HUMAN_URL}")
    else:
        log.append(f"[警告] 找不到 {NODE_CLOSE}，未改")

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
    count_node = _find(wf, NODE_COUNT)
    if count_node and not count_node["parameters"].get("url", "").endswith("/customer_msg_count"):
        problems.append("计数节点 URL 未更新")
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
        json.dump([patched] if was_list else patched, f, ensure_ascii=False, indent=2)
    print("  已写出 " + args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
