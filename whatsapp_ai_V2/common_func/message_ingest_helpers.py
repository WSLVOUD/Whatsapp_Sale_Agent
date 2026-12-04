"""Phase 25 · 消息入库辅助（从 client_data 抽出）。"""
import asyncio
import os
import re
from datetime import datetime
from config.settings import load_settings

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_EMAIL_BLOCK = ("@c.us", "@lid", "@g.us", "@s.whatsapp.net", "example.com")
_PLACEHOLDERS = ("", "待定", "未记录用户信息", "暂无", "未记录")

_PROFILE_ANALYZE_URL = load_settings().ingest.profile_analyze_url
_PROFILE_ANALYZE_ENABLED = (
    load_settings().ingest.profile_analyze_on_message
    and bool(_PROFILE_ANALYZE_URL)
)


async def _mirror_to_conversations(cursor, message_data):
    try:
        phone = message_data.get("phone_number")
        raw_chat = (message_data.get("chat") or "").strip()
        if not phone or not raw_chat:
            return
        role_conv = "user" if (message_data.get("role") or "") == "user" else "ai"
        if raw_chat.lower().startswith(("user:", "ai:", "assistant:")):
            chat = raw_chat
        else:
            chat = f"{role_conv}: {raw_chat}"

        ts = message_data.get("time")
        if isinstance(ts, str):
            try:
                ts = datetime.fromisoformat(ts)
            except Exception:
                ts = datetime.now()
        elif ts is None:
            ts = datetime.now()

        await cursor.execute(
            "SELECT id FROM conversations "
            "WHERE phone_number = %s AND recipient = %s AND role = %s AND chat = %s "
            "  AND time = %s LIMIT 1",
            (phone, message_data.get("recipient"), role_conv, chat, ts))
        if await cursor.fetchone():
            return

        await cursor.execute(
            "INSERT INTO conversations "
            "(phone_number, chat, time, role, recipient, sender_name, filename, "
            "quoted_sender, quoted_text, origin) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (phone, chat, ts, role_conv, message_data.get("recipient"),
             message_data.get("sender_name") or None,
             message_data.get("filename") or None,
             message_data.get("quoted_sender") or None,
             message_data.get("quoted_text") or None,
             message_data.get("origin") or None))
    except Exception as e:
        print(f"[conversations] 补写失败（不影响主流程）: {e}")


async def _auto_capture_contact(cursor, message_data):
    try:
        if (message_data.get("role") or "") != "user":
            return
        phone = message_data.get("phone_number") or ""
        chat = (message_data.get("chat") or "").strip()
        if not phone or not chat:
            return

        email = ""
        for cand in _EMAIL_RE.findall(chat):
            low = cand.lower()
            if any(b in low for b in _EMAIL_BLOCK):
                continue
            email = low
            break

        website = ""
        m_url = re.search(r"(?:https?://|www\.)([a-z0-9\-]+(?:\.[a-z0-9\-]+)+)", chat, re.I)
        if m_url:
            cand = m_url.group(1).lower()
            _BAD_DOMAINS = (
                "amazonaws.com", "ultramsg.com", "ultramsgmedia", "googleusercontent.com",
                "cloudfront.net", "blob.core.windows.net", "aliyuncs.com", "myq.cloud",
                "whatsapp.net", "fbcdn.net", "cdninstagram.com", "s3.", "t.me",
                "we.tl", "wetransfer.com", "youtube.com", "youtu.be", "bit.ly",
            )
            _says_website = bool(re.search(
                r"(网站|官网|网址|website|our site|our web|visit us)", chat, re.I))
            _has_www = "www." in chat.lower()
            if (not any(b in cand for b in _BAD_DOMAINS)
                    and not any(cand.endswith(ext) for ext in
                                (".jpg", ".jpeg", ".png", ".gif", ".pdf", ".mp4", ".webp"))
                    and (_says_website or _has_www)):
                website = cand

        if not email and not website:
            return

        await cursor.execute(
            "SELECT id, email, company FROM customers WHERE phone_number = %s LIMIT 1",
            (phone,))
        row = await cursor.fetchone()
        if not row:
            return

        sets, vals = [], []
        cur_email = str(row.get("email") or "").strip()
        if email and cur_email in _PLACEHOLDERS:
            sets.append("email = %s")
            vals.append(email)
        cur_company = str(row.get("company") or "").strip()
        if website and cur_company in _PLACEHOLDERS:
            sets.append("company = %s")
            vals.append(website)

        if not sets:
            return
        from repositories.crm_customer_write_repository import update_by_id
        await update_by_id(cursor, int(row["id"]), dict(zip(
            [s.split(" = ")[0] for s in sets], vals)))
        print(f"[客户资料] {phone} 自动补记："
              f"{'邮箱 ' + email if email and 'email = %s' in sets else ''}"
              f"{' 官网 ' + website if website and 'company = %s' in sets else ''}")
    except Exception as e:
        print(f"[客户资料] 自动补记失败（忽略）: {e}")


async def _trigger_profile_analyze(phone: str):
    if not _PROFILE_ANALYZE_ENABLED or not phone:
        return
    try:
        import httpx
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(_PROFILE_ANALYZE_URL, params={"ChatID": phone})
            if r.status_code == 200:
                d = r.json()
                print(f"[画像] {phone} 重判 → {d.get('state')} "
                      f"{d.get('profile_type') or d.get('reason') or ''}")
            else:
                print(f"[画像] {phone} 重判 HTTP {r.status_code}")
    except Exception as e:
        print(f"[画像] 通知重判失败（忽略）: {type(e).__name__}: {e}")


def _kick_profile_analyze(phone: str):
    try:
        asyncio.create_task(_trigger_profile_analyze(phone))
    except Exception as e:
        print(f"[画像] 起任务失败（忽略）: {e}")
