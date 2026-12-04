#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
IFP 独立链路每日客户统计（调用 AI 判断“真实需求”）

统计口径：
  · IFP 链路 = customers.recipient = 'sam'（instance195048 / OMNIAI）
  · 客户归属日期 = first_contact.first_message_time；没有则取最早聊天时间
  · 真实需求 = 客户有实际项目/采购意向（问价、问参数、给数量/尺寸/场景、
    要方案/目录、谈合作等），不是只打招呼、道谢、发广告、推销、求职
  · 每个客户调用一次 AI，结果写入 ifp_daily_lead_stats.details；
    同时按天汇总 total_customers / real_demand_customers / no_demand_customers

用法：
  python tools/ifp_lead_stats.py                 # 全量历史
  python tools/ifp_lead_stats.py --rebuild       # 重跑 AI，不用缓存
  python tools/ifp_lead_stats.py --start 2026-10-01 --end 2026-11-11
  python tools/ifp_lead_stats.py --date 2026-11-11
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date, datetime
from pathlib import Path

import pymysql
import requests

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"
TABLE = "ifp_daily_lead_stats"
IFP_RECIPIENT = "sam"


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        os.environ.setdefault(key, val)


def db():
    return pymysql.connect(
        host=os.getenv("WORKFLOW_DB_HOST", ""),
        port=int(os.getenv("WORKFLOW_DB_PORT", "5455")),
        user=os.getenv("WORKFLOW_DB_USER", "root"),
        password=os.getenv("WORKFLOW_DB_PASSWORD", ""),
        database=os.getenv("WORKFLOW_DB_NAME", "rag_flow"),
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=False,
    )


DDL = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
  stat_date DATE NOT NULL,
  total_customers INT NOT NULL DEFAULT 0,
  real_demand_customers INT NOT NULL DEFAULT 0,
  no_demand_customers INT NOT NULL DEFAULT 0,
  failed_customers INT NOT NULL DEFAULT 0,
  details LONGTEXT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (stat_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


def ensure_table(cur) -> None:
    cur.execute(DDL)


def fetch_ifp_customers(cur, start: date | None, end: date | None):
    cur.execute(
        """
        SELECT c.phone_number, c.recipient, c.pushname,
               COALESCE(
                 (SELECT MIN(fc.first_message_time) FROM first_contact fc
                  WHERE fc.phone_number = c.phone_number AND fc.recipient = %s),
                 (SELECT MIN(a.message_time) FROM chat_history_archive a
                  WHERE a.phone_number = c.phone_number)
               ) AS first_time
        FROM customers c
        WHERE c.recipient = %s
        ORDER BY first_time ASC, c.id ASC
        """,
        (IFP_RECIPIENT, IFP_RECIPIENT),
    )
    rows = cur.fetchall()
    out = []
    for r in rows:
        ft = r.get("first_time")
        if not ft:
            continue
        d = ft.date() if isinstance(ft, datetime) else ft
        if start and d < start:
            continue
        if end and d > end:
            continue
        r["stat_date"] = d
        r["first_time"] = ft
        out.append(r)
    return out


def fetch_chat(cur, phone: str, limit: int = 70) -> str:
    cur.execute(
        """
        SELECT role, chat, message_time
        FROM chat_history_archive
        WHERE phone_number = %s
        ORDER BY message_time ASC, id ASC
        LIMIT %s
        """,
        (phone, limit),
    )
    rows = cur.fetchall()
    if not rows:
        return ""
    lines = []
    for r in rows:
        role = (r.get("role") or "").strip()
        who = "客户" if role.lower() in ("user", "customer") else "销售"
        text = (r.get("chat") or "").replace("\n", " ").strip()
        if text:
            lines.append(f"{who}: {text}")
    return "\n".join(lines)[-9000:]


PROMPT = """你是 IFP（智能会议平板 / interactive flat panel / smart board）工厂的销售线索审核员。
根据下面这段 WhatsApp 聊天，判断这个客户是否有“真实需求”。

真实需求的标准（满足任意一条即可）：
- 客户明确在找 IFP / 智能平板 / 会议平板 / 白板 / interactive panel
- 客户给出项目信息：数量、尺寸、场景（教室/会议室/酒店等）、国家/城市、时间
- 客户问价格、报价、参数、型号、方案、目录、交期
- 客户谈合作、代理、分销、采购
- 客户已经/准备下单

不算真实需求：
- 只打招呼、道谢、说 ok、发广告、推销、求职、错号
- 只是随便问问、没有项目或采购意向
- 供应商来推销
- 已经是成交后的售后问题（本次只统计售前线索）

只返回 JSON，不要解释：
{"has_real_demand": true/false, "reason": "一句话理由", "summary": "客户需求一句话，没有就空字符串"}

聊天记录：
---
{chat}
---
"""


def classify_with_ai(chat: str) -> dict:
    if not chat.strip():
        return {
            "has_real_demand": False,
            "reason": "没有聊天记录，无法判断",
            "summary": "",
            "failed": True,
        }

    base = os.getenv("OPENAI_API_BASE", "https://api.deepseek.com").rstrip("/")
    url = base + "/chat/completions"
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("OPENAI_API_KEY 为空")

    payload = {
        "model": os.getenv("IFP_STATS_MODEL", "deepseek-v4-flash"),
        "messages": [{"role": "user", "content": PROMPT.replace("{chat}", chat)}],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    last_err = ""
    for attempt in range(3):
        try:
            resp = requests.post(
                url,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json=payload,
                timeout=60,
            )
            if resp.status_code >= 400:
                last_err = f"HTTP {resp.status_code}: {resp.text[:200]}"
                time.sleep(1 + attempt)
                continue
            data = resp.json()
            text = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
            text = (text or "").strip()
            if text.startswith("```"):
                text = text.strip("`")
                text = text.split("\n", 1)[-1]
            obj = json.loads(text)
            return {
                "has_real_demand": bool(obj.get("has_real_demand")),
                "reason": str(obj.get("reason") or "")[:300],
                "summary": str(obj.get("summary") or "")[:500],
                "failed": False,
            }
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
            time.sleep(1 + attempt)
    return {
        "has_real_demand": False,
        "reason": f"AI 判断失败: {last_err}"[:300],
        "summary": "",
        "failed": True,
    }


def load_cached(cur, stat_date: date) -> dict:
    cur.execute(f"SELECT details FROM {TABLE} WHERE stat_date=%s", (stat_date,))
    row = cur.fetchone()
    if not row or not row.get("details"):
        return {}
    try:
        data = json.loads(row["details"])
        return {str(x.get("phone_number")): x for x in data if x.get("phone_number")}
    except Exception:
        return {}


def main() -> int:
    load_env(ENV_PATH)
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", help="开始日期 YYYY-MM-DD")
    ap.add_argument("--end", help="结束日期 YYYY-MM-DD")
    ap.add_argument("--date", help="只跑某一天 YYYY-MM-DD")
    ap.add_argument("--rebuild", action="store_true", help="重跑 AI，不使用已有结果")
    ap.add_argument("--dry-run", action="store_true", help="只分析并打印，不写库")
    args = ap.parse_args()

    start = date.fromisoformat(args.start) if args.start else None
    end = date.fromisoformat(args.end) if args.end else None
    if args.date:
        start = end = date.fromisoformat(args.date)

    conn = db()
    try:
        with conn.cursor() as cur:
            ensure_table(cur)
            customers = fetch_ifp_customers(cur, start, end)
            print(f"IFP 客户数：{len(customers)}")

            by_date: dict[date, list] = {}
            for c in customers:
                by_date.setdefault(c["stat_date"], []).append(c)

            for d in sorted(by_date):
                people = by_date[d]
                # 当天每次重跑都重新判断，避免上午判“无需求”后下午有需求却沿用旧缓存
                cached = {} if (args.rebuild or d == date.today()) else load_cached(cur, d)
                details = []
                real = no = failed = 0
                for c in people:
                    phone = c["phone_number"]
                    if phone in cached:
                        item = cached[phone]
                        item.update({"phone_number": phone, "pushname": c.get("pushname") or ""})
                    else:
                        chat = fetch_chat(cur, phone)
                        item = classify_with_ai(chat)
                        item.update({
                            "phone_number": phone,
                            "pushname": c.get("pushname") or "",
                            "first_time": c["first_time"].strftime("%Y-%m-%d %H:%M:%S")
                            if isinstance(c["first_time"], datetime) else str(c["first_time"]),
                        })
                        print(f"  {phone} {c.get('pushname') or ''}: "
                              f"{'有需求' if item['has_real_demand'] else '无需求'} - {item['reason'][:60]}")
                        time.sleep(0.3)

                    if item.get("failed"):
                        failed += 1
                    elif item.get("has_real_demand"):
                        real += 1
                    else:
                        no += 1
                    details.append(item)

                total = len(people)
                payload = json.dumps(details, ensure_ascii=False)
                print(f"{d} 总数={total} 有需求={real} 无需求={no} 失败={failed}")
                if args.dry_run:
                    continue
                cur.execute(
                    f"""
                    INSERT INTO {TABLE}
                      (stat_date,total_customers,real_demand_customers,no_demand_customers,
                       failed_customers,details)
                    VALUES (%s,%s,%s,%s,%s,%s)
                    ON DUPLICATE KEY UPDATE
                      total_customers=VALUES(total_customers),
                      real_demand_customers=VALUES(real_demand_customers),
                      no_demand_customers=VALUES(no_demand_customers),
                      failed_customers=VALUES(failed_customers),
                      details=VALUES(details)
                    """,
                    (d, total, real, no, failed, payload),
                )
                conn.commit()
    finally:
        conn.close()

    if not args.dry_run:
        print(f"已写入 {TABLE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
