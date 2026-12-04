"""阶段十二：上线后只读验证（不写入、不发送、不改配置）。

设计原则：
    * 只发 GET，绝不 POST；不碰消息、不发 WhatsApp。
    * 默认只打印，不落盘。
    * 需要鉴权时用 --token 追加 query 参数（与现有前端一致）。
    * 数据库检查只**打印 SQL**，由人工在只读账号下执行。

用法：
    python tools/verify_post_deploy.py --base6001 http://127.0.0.1:6001 \
        --base6003 http://127.0.0.1:6003 --phone 8619926823167@c.us \
        --recipient ethan.dai [--token xxx] [--print-sql]

退出码：0 全部通过；1 有失败；2 参数/网络错误。
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT = 6.0


# --------------------------------------------------------------------------
# 纯函数：便于离线测试，不依赖网络
# --------------------------------------------------------------------------
def check_docs(ok: bool, status: int) -> list[str]:
    return [] if ok and status == 200 else [f"/docs 期望 200，实际 {status}"]


def check_can_ai(payload) -> list[str]:
    problems = []
    if not isinstance(payload, dict):
        return ["can_ai 返回不是 JSON 对象"]
    if "allow" not in payload:
        problems.append("can_ai 缺 allow 字段")
    elif not isinstance(payload["allow"], bool):
        problems.append(f"allow 应为布尔，实际 {type(payload['allow']).__name__}")
    if "reason" not in payload:
        problems.append("can_ai 缺 reason 字段")
    if payload.get("allow") is False and not payload.get("reason"):
        problems.append("allow=false 但 reason 为空，无法排查")
    if payload.get("allow") is True and payload.get("reason") != "ok":
        problems.append(f"allow=true 时 reason 应为 ok，实际 {payload.get('reason')!r}")
    return problems


def check_gate_stats(payload) -> list[str]:
    problems = []
    if not isinstance(payload, dict):
        return ["gate_stats 返回不是 JSON 对象"]
    for key in ("total", "counts", "last"):
        if key not in payload:
            problems.append(f"gate_stats 缺 {key} 字段")
    if "total" in payload and not isinstance(payload["total"], int):
        problems.append("total 应为整数")
    if "counts" in payload and not isinstance(payload["counts"], dict):
        problems.append("counts 应为对象")
    return problems


def check_owner(payload) -> list[str]:
    problems = []
    if not isinstance(payload, dict):
        return ["owner 返回不是 JSON 对象"]
    if payload.get("state") not in ("success", "failed"):
        problems.append(f"owner.state 异常: {payload.get('state')!r}")
    if payload.get("state") == "success":
        if "recipient" not in payload:
            problems.append("owner 缺 recipient")
        if not isinstance(payload.get("recipients"), list):
            problems.append("owner.recipients 应为数组")
        owners = payload.get("recipients") or []
        if len(owners) == 1 and payload.get("recipient") != owners[0]:
            problems.append("单一负责人时 recipient 与 recipients 不一致")
        if len(owners) > 1 and payload.get("recipient"):
            problems.append("多负责人时 recipient 必须为空（不能猜）")
    return problems


SQL_CHECKS = """-- 只读：在只读账号下执行，确认迁移与数据形态
SELECT TABLE_NAME, COLUMN_NAME FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA = DATABASE()
  AND COLUMN_NAME IN ('origin','takeover_by','takeover_at','takeover_reason')
ORDER BY TABLE_NAME, COLUMN_NAME;

SHOW TABLES LIKE 'outbound_origin';

-- 最近 10 条消息的来源分布（确认新代码在写 origin）
SELECT origin, COUNT(*) AS c
FROM chat_history_archive
WHERE message_time >= NOW() - INTERVAL 1 DAY
GROUP BY origin ORDER BY c DESC;

-- 最近 24 小时 AI 拒绝原因（需 6003 的 gate_stats，也可对比日志）
SELECT COUNT(*) AS paused_ish FROM ai_runs
WHERE status <> 'done' AND created_at >= NOW() - INTERVAL 1 DAY;

-- 确认没有 take_over 与 ai_state 互斥的异常样本（人工判断）
SELECT phone_number, recipient, ai_state, takeover_by
FROM customer_contact_states
WHERE takeover_by IS NOT NULL AND takeover_by <> ''
LIMIT 20;
"""


# --------------------------------------------------------------------------
# 网络
# --------------------------------------------------------------------------
def _get(url: str, token: str = "") -> tuple[int, object]:
    if token:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}token={urllib.parse.quote(token)}"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(body)
            except json.JSONDecodeError:
                return resp.status, body
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        return e.code, body
    except Exception as e:
        return 0, f"{type(e).__name__}: {e}"


def _report(name: str, problems: list[str]) -> bool:
    if problems:
        print(f"[FAIL] {name}")
        for p in problems:
            print(f"       - {p}")
        return False
    print(f"[PASS] {name}")
    return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="上线后只读验证")
    ap.add_argument("--base6001", default="http://127.0.0.1:6001")
    ap.add_argument("--base6003", default="http://127.0.0.1:6003")
    ap.add_argument("--phone", default="8619926823167@c.us")
    ap.add_argument("--recipient", default="ethan.dai")
    ap.add_argument("--token", default="")
    ap.add_argument("--print-sql", action="store_true")
    args = ap.parse_args(argv)

    results = []

    st, _ = _get(f"{args.base6001}/docs", args.token)
    results.append(_report("6001 /docs", check_docs(st == 200, st)))

    st, _ = _get(f"{args.base6003}/docs", args.token)
    results.append(_report("6003 /docs", check_docs(st == 200, st)))

    q = urllib.parse.urlencode({"phone_number": args.phone, "recipient": args.recipient})
    st, body = _get(f"{args.base6001}/client/can_ai?{q}", args.token)
    probs = [] if st == 200 else [f"HTTP {st}"]
    if not probs:
        probs = check_can_ai(body)
    results.append(_report("6001 /client/can_ai", probs))

    st, body = _get(f"{args.base6003}/agents/gate_stats", args.token)
    probs = [] if st == 200 else [f"HTTP {st}"]
    if not probs:
        probs = check_gate_stats(body)
    results.append(_report("6003 /agents/gate_stats", probs))

    q = urllib.parse.urlencode({"phone": args.phone})
    st, body = _get(f"{args.base6003}/follower/owner?{q}", args.token)
    probs = [] if st == 200 else [f"HTTP {st}"]
    if not probs:
        probs = check_owner(body)
    results.append(_report("6003 /follower/owner", probs))

    if args.print_sql:
        print("\n" + SQL_CHECKS)

    passed = sum(1 for r in results if r)
    print(f"\n{passed}/{len(results)} 项通过")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
