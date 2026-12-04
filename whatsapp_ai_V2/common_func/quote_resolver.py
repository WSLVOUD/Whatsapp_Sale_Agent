"""Phase 25 · 引用消息解析（从 client_data 抽出）。"""
from datetime import datetime, timedelta, timezone

from common_func.client_data_utils import (
    quote_media_label as _quote_media_label_impl,
    quote_url as _quote_url_impl,
)

BUSINESS_TIMEZONE = timezone(timedelta(hours=8))


def _quote_url(chat):
    return _quote_url_impl(chat)


def _quote_media_label(chat, filename):
    return _quote_media_label_impl(chat, filename)


async def _nearby_media_quote(cursor, phone, recipient, ref_time, seconds=300):
    if not phone or not ref_time:
        return ""
    sql = (
        "SELECT chat, filename, message_time FROM chat_history_archive "
        "WHERE phone_number=%s "
        "AND message_time BETWEEN %s - INTERVAL %s SECOND AND %s + INTERVAL 15 SECOND "
        "AND ((filename IS NOT NULL AND filename<>'') OR chat LIKE 'http%%') "
    )
    params = [phone, ref_time, int(seconds), ref_time]
    if recipient:
        sql += "AND recipient=%s "
        params.append(recipient)
    sql += "ORDER BY ABS(TIMESTAMPDIFF(SECOND, message_time, %s)) LIMIT 30"
    params.append(ref_time)
    try:
        await cursor.execute(sql, tuple(params))
        for row in (await cursor.fetchall()) or []:
            label = _quote_media_label(row.get("chat"), row.get("filename"))
            url = _quote_url(row.get("chat"))
            if label and url.startswith("http"):
                return f"[{label}] {url}"[:500]
            if row.get("filename"):
                if url.startswith("http"):
                    return f"[{row['filename']}] {url}"[:500]
                return str(row["filename"])[:500]
    except Exception as e:
        print(f"[引用] 附近媒体查找失败（忽略）: {e}")
    return ""


async def resolve_quoted_text(cursor, quoted_id, phone="", recipient="", ref_time=None):
    qid = str(quoted_id or "").strip()
    if not qid:
        return ""
    if qid in ("[文件]（链接）", "[文件]", "[图片]", "[视频]", "[语音]"):
        if not ref_time:
            ref_time = datetime.now(BUSINESS_TIMEZONE).replace(tzinfo=None)
        return await _nearby_media_quote(cursor, phone, recipient, ref_time)
    if not qid.startswith(("true_", "false_")):
        return ""

    row = None
    try:
        sql = ("SELECT chat, filename, message_time, phone_number, recipient "
               "FROM chat_history_archive WHERE msgid=%s")
        params = [qid]
        if recipient:
            sql += " AND recipient=%s"
            params.append(recipient)
        sql += " ORDER BY id DESC LIMIT 1"
        await cursor.execute(sql, tuple(params))
        row = await cursor.fetchone()
    except Exception as e:
        print(f"[引用] 按 id 查询失败（忽略）: {e}")
        return ""

    if row:
        label = _quote_media_label(row.get("chat"), row.get("filename"))
        url = _quote_url(row.get("chat"))
        if label and url.startswith("http"):
            return f"[{label}] {url}"[:500]
        if row.get("filename"):
            if url.startswith("http"):
                return f"[{row['filename']}] {url}"[:500]
            return str(row["filename"])[:500]
        if url.startswith("http") and "ultramsgmedia" not in url.lower():
            return url[:500]
        if row.get("chat") and not url.startswith("http"):
            return str(row.get("chat")).strip()[:300]
        phone = phone or row.get("phone_number") or ""
        recipient = recipient or row.get("recipient") or ""
        ref_time = ref_time or row.get("message_time")

    if not qid.startswith("true_"):
        return ""
    if not ref_time:
        ref_time = datetime.now(BUSINESS_TIMEZONE).replace(tzinfo=None)
    return await _nearby_media_quote(cursor, phone, recipient, ref_time)
