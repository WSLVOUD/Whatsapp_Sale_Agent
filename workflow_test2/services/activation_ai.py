"""激活客户AI（Phase 36）：首条定制消息 + 每客户一次 + 失败重试 + 客户回复提醒。

规则：
  · 只有客户在「激活客户」（state_follow=1）时才允许开启；
  · 开启后第一件事：以「当前负责人（捞起这个客户的业务员）」的身份发一条消息——
    自我介绍、问上一次屏幕项目进展、告知有新屏幕项目计划可以找我；
    有项目信息时让模型基于项目信息写，没有项目信息时用固定文案；
  · 这条消息每个客户只发一次；失败重试，重试仍失败标记 `failed`；
  · 之后完全交给跟踪反馈 AI（计划、定时发送、额度、暂停/接管都沿用）。
"""
from __future__ import annotations

import asyncio
import json
import re

from dbmysql.repositories.connection_helpers import (
    DictCursor, open_autocommit_connection,
)

MAX_ATTEMPTS = 3
RETRY_DELAYS = (300, 900)          # 首次失败后 5 分钟、再 15 分钟
_INTRO_SOURCE = "activation_ai"

_DDL = """
CREATE TABLE IF NOT EXISTS activation_intro (
  phone_number VARCHAR(64) NOT NULL,
  recipient VARCHAR(64) NOT NULL,
  status VARCHAR(16) NOT NULL DEFAULT 'pending',
  attempts INT NOT NULL DEFAULT 0,
  sent_at DATETIME(3) NULL,
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
    ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (phone_number, recipient)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
"""

_ensured = False
_tasks: set = set()
_running: set = set()

_FALLBACK_INTRO = (
    "Hi, this is {name} from iSEMC. I'd like to check in on your display project — "
    "how is it going? If you have any new screen project plans, please let me know "
    "and I'll do my best to help."
)


async def _db():
    return await open_autocommit_connection()


async def _ensure(cur) -> None:
    global _ensured
    if _ensured:
        return
    await cur.execute(_DDL)
    _ensured = True


async def get_intro(phone: str, recipient: str) -> dict | None:
    conn = await _db()
    try:
        async with conn.cursor(DictCursor) as cur:
            await _ensure(cur)
            await cur.execute(
                "SELECT phone_number, recipient, status, attempts, sent_at "
                "FROM activation_intro WHERE phone_number=%s AND recipient=%s",
                (phone, recipient))
            row = await cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


async def _mark(phone: str, recipient: str, status: str, attempts: int) -> None:
    conn = await _db()
    try:
        async with conn.cursor() as cur:
            await _ensure(cur)
            await cur.execute(
                "INSERT INTO activation_intro "
                "(phone_number, recipient, status, attempts, sent_at) "
                "VALUES (%s, %s, %s, %s, IF(%s='sent', NOW(3), NULL)) "
                "ON DUPLICATE KEY UPDATE status=VALUES(status), "
                "  attempts=VALUES(attempts), "
                "  sent_at=IF(VALUES(status)='sent', NOW(3), sent_at)",
                (phone, recipient, status, int(attempts), status))
        await conn.commit()
    finally:
        conn.close()


def _project_text(raw) -> str:
    if not raw:
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    try:
        obj = json.loads(text)
    except Exception:
        return text
    if isinstance(obj, dict):
        if obj.get("details"):
            return str(obj["details"]).strip()
        return "；".join(f"{k}: {v}" for k, v in obj.items() if v)
    return str(obj)


async def _load_context(phone: str, recipient: str) -> dict:
    ctx = {"pushname": "", "country": "", "project": "", "dialog": ""}
    conn = await _db()
    try:
        async with conn.cursor(DictCursor) as cur:
            await cur.execute(
                "SELECT pushname, company, email, country FROM customers "
                "WHERE phone_number=%s LIMIT 1", (phone,))
            cust = await cur.fetchone() or {}
            ctx["pushname"] = cust.get("pushname") or ""
            ctx["country"] = cust.get("country") or ""

            project = ""
            await cur.execute(
                "SELECT project_info FROM sales WHERE phone_number=%s AND recipient=%s "
                "ORDER BY id DESC LIMIT 1", (phone, recipient))
            row = await cur.fetchone()
            project = _project_text((row or {}).get("project_info"))
            if not project:
                await cur.execute(
                    "SELECT project_info FROM sales WHERE phone_number=%s "
                    "ORDER BY id DESC LIMIT 1", (phone,))
                project = _project_text((await cur.fetchone() or {}).get("project_info"))
            if not project:
                await cur.execute(
                    "SELECT project_info FROM client_infos WHERE phone_number=%s "
                    "ORDER BY id DESC LIMIT 1", (phone,))
                project = _project_text((await cur.fetchone() or {}).get("project_info"))
            ctx["project"] = project

            await cur.execute(
                "SELECT role, chat FROM chat_history_archive WHERE phone_number=%s "
                "ORDER BY id DESC LIMIT 10", (phone,))
            rows = list(await cur.fetchall() or [])
        rows.reverse()
        lines = []
        for r in rows:
            who = "customer" if (r.get("role") or "") == "user" else "sales"
            text = re.sub(r"^(user|ai|assistant):\s*", "", (r.get("chat") or "").strip())
            if text:
                lines.append(f"{who}: {text[:300]}")
        ctx["dialog"] = "\n".join(lines)
    finally:
        conn.close()
    return ctx


def _build_prompt(name: str, ctx: dict) -> str:
    return (
        "You write the first WhatsApp message on behalf of a real salesperson.\n"
        f"Salesperson name: {name} (from iSEMC, a display manufacturer in Shenzhen).\n"
        f"Customer name: {ctx.get('pushname') or 'unknown'}; country: {ctx.get('country') or 'unknown'}.\n"
        f"Last screen project information: {ctx.get('project') or '(none)'}\n"
        f"Recent chat:\n{ctx.get('dialog') or '(no chat history)'}\n\n"
        "Write ONE short WhatsApp message in the customer's own language "
        "(match the customer's recent messages; if unknown, use English).\n"
        "It must contain exactly these three things, in a natural tone:\n"
        f"1) introduce yourself as {name} from iSEMC (a real person; NEVER mention AI, "
        "assistant, bot, system, takeover or a previous salesperson);\n"
        "2) ask how their last screen project is going (refer to the project information "
        "when it exists);\n"
        "3) say that if they have any new screen project plans, they can tell you and "
        "you will do your best to help.\n"
        "No prices, no discounts, no promises. At most 3 sentences. "
        "Output only the message text, no quotes, no explanation."
    )


async def _compose(phone: str, recipient: str) -> str:
    from wa_send import salesperson_display_name
    name = salesperson_display_name(recipient) or "iSEMC"
    ctx = await _load_context(phone, recipient)
    if not (ctx.get("project") or "").strip():
        # 没有任何项目信息 → 固定文案
        return _FALLBACK_INTRO.format(name=name)

    try:
        from agents_tools.skill_customer import _call_model
        from llm_system.reply_guard import sanitize_reply, strip_analysis
        raw = await _call_model(_build_prompt(name, ctx))
        text = sanitize_reply(strip_analysis((raw or "").strip()))
        return (text or "").strip()
    except Exception as e:
        print(f"[激活AI] 生成首条消息失败（用固定文案）: {type(e).__name__}: {e}")
        return _FALLBACK_INTRO.format(name=name)


async def _send_once(phone: str, recipient: str) -> bool:
    text = await _compose(phone, recipient)
    if not text:
        return False
    from services.unified_send_service import send_via_unified
    ok, info = await send_via_unified(
        phone, text, source=_INTRO_SOURCE, recipient=recipient)
    print(f"[激活AI] {phone}/{recipient} 首条消息发送={ok} {info}")
    return bool(ok)


async def _run(phone: str, recipient: str) -> None:
    key = f"{phone}|{recipient}"
    if key in _running:
        return
    _running.add(key)
    try:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            current = await get_intro(phone, recipient)
            if current and current.get("status") == "sent":
                return
            try:
                ok = await _send_once(phone, recipient)
            except Exception as e:
                print(f"[激活AI] 第 {attempt} 次发送异常: {type(e).__name__}: {e}")
                ok = False
            if ok:
                await _mark(phone, recipient, "sent", attempt)
                return
            await _mark(phone, recipient, "pending", attempt)
            if attempt < MAX_ATTEMPTS:
                await asyncio.sleep(RETRY_DELAYS[attempt - 1])
        await _mark(phone, recipient, "failed", MAX_ATTEMPTS)
        print(f"[激活AI] {phone}/{recipient} 首条消息重试后仍失败，已标记 failed")
    finally:
        _running.discard(key)


def schedule_intro(phone: str, recipient: str) -> bool:
    """接口调用：后台发首条消息（不阻塞切换请求）。"""
    if not phone or not recipient:
        return False
    task = asyncio.create_task(_run(phone, recipient))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return True


async def notify_activation_reply(phone: str, recipient: str) -> None:
    """客户回复激活客户AI 时提醒业务员（未处理前只提醒一次）。"""
    try:
        from agents_tools.notify_tools import notify_human
        await notify_human(phone=phone, reason="客户被激活",
                           question="客户被激活请前往查看",
                           recipient=recipient or "")
    except Exception as e:
        print(f"[激活AI] 客户回复提醒失败（忽略）: {type(e).__name__}: {e}")
