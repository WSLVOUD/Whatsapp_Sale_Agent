"""邮箱客户资料回填：把历史邮件里的项目内容补进 CRM 右栏

背景：
    只有为客户开了「邮箱客户」以后才写右侧资料，之前的邮件客户
    （phone_number = email-xxxx）右栏一直是空的。
    这里提供一个批量回填接口：读服务器上保存的 .eml → 总结 → 写 client_infos。

用法（在服务器上访问）：
    GET /email_backfill/run?limit=20&dry=1     先看会处理哪些（不写库）
    GET /email_backfill/run?limit=20           真写
    GET /email_backfill/stats                 看还有多少没补
"""

import os
from config.settings import load_settings

import aiomysql
from fastapi import APIRouter, Query

from dbmysql.caozuo import get_db_connection

router = APIRouter(prefix="/email_backfill", tags=["email-backfill"])

# 邮件原文在服务器上的存放目录（received_mails.file_path 是绝对路径）
MAIL_BASE = load_settings().misc.mail_storage_base or "/data/mails"

# 这些发件人不是询盘（系统通知 / 货代 / 同行 / 自家），不要拿来总结
_SKIP_SENDERS = (
    "isemc.com", "mingdao", "mingdaoyun", "noreply", "no-reply", "postmaster",
    "mailer-daemon", "weixin.qq.com", "semrush", "aioseo", "icopify",
    "amassfreight", "kaiyuancn", "penavico", "ecuworldwide", "brevosend",
    "australiadirectfreight", "goldluckled", "kindomled", "alibaba", "made-in-china",
)


def _skip_sender(sender: str) -> bool:
    s = (sender or "").lower()
    return any(bad in s for bad in _SKIP_SENDERS)


def _read_eml(file_path: str) -> bytes:
    """读 .eml；file_path 可能是绝对路径，也可能只是文件名"""
    candidates = [file_path]
    if not os.path.isabs(file_path):
        candidates = [os.path.join(MAIL_BASE, file_path), file_path]
    for p in candidates:
        try:
            if p and os.path.exists(p):
                with open(p, "rb") as f:
                    return f.read()
        except Exception:
            continue
    return b""


async def _pending(limit: int):
    """找出「邮箱客户 + 右栏项目信息为空」的名单，带上最近一封邮件的路径"""
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                """SELECT c.phone_number, c.email, c.pushname, c.recipient,
                          ci.project_info
                   FROM customers c
                   LEFT JOIN client_infos ci ON ci.phone_number = c.phone_number
                   WHERE c.phone_number LIKE 'email-%'
                     AND c.email IS NOT NULL AND c.email <> ''
                     AND (ci.project_info IS NULL
                          OR ci.project_info = ''
                          OR ci.project_info = 'null'
                          OR ci.project_info = '{}')
                   ORDER BY c.id DESC"""
            )
            customers = await cur.fetchall()

            out = []
            for cust in customers:
                addr = (cust.get("email") or "").strip().lower()
                if not addr:
                    continue
                await cur.execute(
                    "SELECT uid, subject, sender, send_date, file_path, account_email "
                    "FROM received_mails WHERE LOWER(sender) LIKE %s "
                    "ORDER BY send_date DESC LIMIT 1", ("%" + addr + "%",))
                mail = await cur.fetchone()
                if not mail:
                    continue
                if _skip_sender(mail.get("sender") or ""):
                    continue
                out.append({**cust, "mail": mail})
                if len(out) >= limit:
                    break
            return out


@router.get("/stats")
async def stats():
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT COUNT(*) n FROM customers WHERE phone_number LIKE 'email-%'")
            total = (await cur.fetchone())["n"]
            await cur.execute(
                """SELECT COUNT(*) n FROM customers c
                   LEFT JOIN client_infos ci ON ci.phone_number = c.phone_number
                   WHERE c.phone_number LIKE 'email-%'
                     AND (ci.project_info IS NULL OR ci.project_info IN ('', 'null', '{}'))""")
            empty = (await cur.fetchone())["n"]
    return {"邮箱客户总数": total, "项目信息为空": empty, "已填": total - empty}


@router.get("/run")
async def run(limit: int = Query(10, ge=1, le=50), dry: int = Query(0)):
    from api.email_system import _parse_full_email
    from api.email_project import summarize_email_to_customer

    rows = await _pending(limit)
    results = []
    for r in rows:
        phone = r["phone_number"]
        mail = r["mail"]
        raw = _read_eml(mail.get("file_path") or "")
        item = {"phone": phone, "subject": (mail.get("subject") or "")[:60],
                "eml": bool(raw)}
        if not raw:
            item["state"] = "eml 读不到"
            results.append(item)
            continue
        if dry:
            parsed = _parse_full_email(raw)
            item["body_len"] = len(parsed.get("body_text") or "")
            item["state"] = "dry-run"
            results.append(item)
            continue
        try:
            parsed = _parse_full_email(raw)
            res = await summarize_email_to_customer(
                phone, parsed.get("subject", ""), parsed.get("body_text", ""),
                from_email=(r.get("email") or ""))
            item["state"] = res.get("state")
            item["details"] = (res.get("details") or "")[:80]
        except Exception as e:
            item["state"] = f"失败 {type(e).__name__}: {e}"
        results.append(item)

    return {"处理": len(results), "结果": results}
