"""客户聊了很多、但「项目信息」还空着 → 自动从聊天记录总结补上

背景：
    AI 是靠工具 update_info 写项目信息的，模型经常只写姓名/邮箱，忘了写需求，
    CRM 右栏就一直是「未记录项目信息」。业务员看着一堆聊天却看不到要点。

做法（后台，每 2 分钟一轮）：
    ① 找 project_info 为空、且最近 24 小时聊天 >= MIN_MSGS 条的客户
    ② 取最近 N 条聊天记录，让模型压成一句中文需求摘要
    ③ 写进 client_infos.project_info（格式和 update_info 一致）
    每轮最多处理 MAX_PER_RUN 个，避免给模型太大压力。
"""

import asyncio
import json
import os
from datetime import datetime

import aiomysql
from openai import OpenAI

from dbmysql.caozuo import get_db_connection
from config.settings import load_settings

_S = load_settings()
ENABLED = _S.backfill.enabled
INTERVAL = _S.backfill.interval
MIN_MSGS = _S.backfill.min_msgs
MAX_PER_RUN = _S.backfill.max_per_run
LOOKBACK_HOURS = _S.backfill.lookback_hours
TAKE_MSGS = 40

_client = None
_task = None

# Phase 15.7：project_info 写入使用进程级共享 CrmClient（测试仍可覆盖本模块变量）。
_CRM_CLIENT = None


def _get_crm_client():
    global _CRM_CLIENT
    if _CRM_CLIENT is None:
        from clients.crm_client import get_shared_crm_client
        _CRM_CLIENT = get_shared_crm_client()
    return _CRM_CLIENT


def _llm():
    global _client
    if _client is None:
        _client = OpenAI(api_key=_S.research.openai_api_key,
                         base_url=_S.research.openai_api_base)
    return _client


_PROMPT = """You are a sales assistant. Read this WhatsApp conversation and write ONE dense
Chinese sentence (<=120 Chinese characters) describing the customer's project requirement:
product line (LED/LCD/IFP), size or quantity, indoor or outdoor, scene, and what they still need.

Return ONLY the sentence. No quotes, no labels, no explanation.
If the conversation contains no real requirement, return exactly: NONE"""


def _summarize(lines: str) -> str:
    try:
        resp = _llm().chat.completions.create(
            model="deepseek-v4-flash",
            messages=[{"role": "system", "content": _PROMPT},
                      {"role": "user", "content": lines[:6000]}],
            temperature=0.1, max_tokens=2000,
        )
        text = (resp.choices[0].message.content or "").strip()
        if not text or "NONE" in text.upper()[:10]:
            return ""
        return text.replace("\n", " ")[:300]
    except Exception as e:
        print(f"[项目补全] 模型失败: {type(e).__name__}: {e}")
        return ""


async def _candidates():
    """找需要补项目信息的客户"""
    sql = """
        SELECT a.phone_number, MAX(a.recipient) recipient, COUNT(*) n
        FROM chat_history_archive a
        LEFT JOIN client_infos c ON c.phone_number = a.phone_number
        WHERE a.message_time >= NOW() - INTERVAL %s HOUR
          AND a.phone_number NOT LIKE 'email-%%'
          AND (c.project_info IS NULL OR JSON_LENGTH(c.project_info) = 0
               OR JSON_UNQUOTE(JSON_EXTRACT(c.project_info, '$.details')) IS NULL)
        GROUP BY a.phone_number
        HAVING n >= %s
        ORDER BY n DESC
        LIMIT %s
    """
    try:
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(sql, (LOOKBACK_HOURS, MIN_MSGS, MAX_PER_RUN))
                return await cur.fetchall()
    except Exception as e:
        print(f"[项目补全] 查询候选失败: {e}")
        return []


async def _history(phone: str) -> str:
    try:
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT role, chat FROM chat_history_archive WHERE phone_number=%s "
                    "ORDER BY id DESC LIMIT %s", (phone, TAKE_MSGS))
                rows = await cur.fetchall()
        rows.reverse()
        out = []
        for r in rows:
            who = "客户" if (r["role"] or "") == "user" else "我方"
            txt = str(r["chat"] or "").strip()
            if txt.startswith("https://"):
                continue
            out.append(f"{who}: {txt[:300]}")
        return "\n".join(out)
    except Exception as e:
        print(f"[项目补全] 取历史失败: {e}")
        return ""


async def _write(phone: str, details: str) -> bool:
    """写 client_infos.project_info（Phase 13 · Batch 1：经 6001 内部 API）。

    原语义（UPDATE，未命中则 INSERT）由 6001
    `POST /internal/crm/client_infos_project_info` 保持一致。
    失败返回 False，不向上抛。
    """
    today = datetime.now().strftime("%Y-%m-%d")
    payload = json.dumps({"details": details, "follow_time": today}, ensure_ascii=False)
    try:
        result = await _get_crm_client().write_project_info(phone, payload)
        if not isinstance(result, dict):
            print(f"[项目补全] 写库失败 {phone}: 响应非法")
            return False
        if not result.get("ok"):
            print(f"[项目补全] 写库失败 {phone}: {result.get('reason')}")
            return False
        return True
    except Exception as e:
        print(f"[项目补全] 写库失败 {phone}: {e}")
        return False


async def scan_once():
    cands = await _candidates()
    for c in cands:
        phone = c["phone_number"]
        hist = await _history(phone)
        if not hist.strip():
            continue
        details = _summarize(hist)
        if not details:
            continue
        if await _write(phone, details):
            print(f"[项目补全] {phone} 已补上项目信息: {details[:50]}")


async def _loop():
    await asyncio.sleep(45)
    if not ENABLED:
        print("[项目补全] 已关闭")
        return
    print(f"[项目补全] 已启动：每 {INTERVAL} 秒检查一次")
    while True:
        try:
            await scan_once()
        except Exception as e:
            print(f"[项目补全] 本轮失败（忽略）: {type(e).__name__}: {e}")
        await asyncio.sleep(max(60, INTERVAL))


def start():
    global _task
    if _task and not _task.done():
        return
    _task = asyncio.create_task(_loop())
