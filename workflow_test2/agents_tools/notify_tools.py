"""Phase 25 · 人工提醒辅助（从 sale_tool 抽出）。"""
import aiomysql

from agents_tools.alert_tools import create_ai_alert
from agents_tools.customer_tools import query_customers
from services.agent_config import IFP_RECIPIENTS as _IFP_RECIPIENTS

_PRICE_KEYS = (
    "price", "prices", "pricing", "quote", "quotation",
    "proforma", "invoice", "discount", "budget", "how much", "cost",
    "harga", "penawaran", "biaya", "precio", "cotizacion", "cotización",
    "presupuesto", "devis", "prix", "سعر", "تكلفة",
    "价格", "报价", "报价单", "多少钱", "折扣", "预算", "单价",
    "ราคา", "giá", "báo giá", "価格", "見積",
)


async def _latest_customer_message(phone: str, recipient: str) -> tuple:
    try:
        from dbmysql.caozuo import get_db_connection
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT chat, msgid, message_time FROM chat_history_archive "
                    "WHERE phone_number = %s AND recipient = %s AND role = 'user' "
                    "ORDER BY id DESC LIMIT 1",
                    (phone, recipient))
                row = await cursor.fetchone()
                if not row:
                    return ("", "", None)
                return (row.get("chat") or "", row.get("msgid") or "",
                        row.get("message_time"))
    except Exception as e:
        print(f"[通知人工] 取最后一条消息失败: {e}")
        return ("", "", None)


async def notify_human(phone: str, reason: str = "", question: str = "",
                       recipient: str = ""):
    try:
        info = await query_customers(phone_number=phone) or {}
        owner = (info.get("recipient") or "").strip()
        recipient = (recipient or "").strip()

        try:
            from agents_tools.accounts import CASE_VIDEO_ACCOUNTS as _ACC
            _known = set(_ACC.keys())
        except Exception:
            _known = set()
        try:
            _known |= set(_IFP_RECIPIENTS)
        except Exception:
            pass
        if recipient and _known and recipient.lower() not in {k.lower() for k in _known}:
            print(f"[通知人工] recipient='{recipient}' 不是已知业务员，改用客户负责人 '{owner}'")
            recipient = ""
        recipient = recipient or owner

        pushname = info.get("pushname") or ""
        if not recipient:
            raise ValueError("业务账号缺失，拒绝创建未归属的 AI 提醒")

        _msg_id = ""
        _msg_time = None
        if not question:
            question, _msg_id, _msg_time = await _latest_customer_message(phone, recipient)
            question = question or ""
        else:
            try:
                _last_text, _msg_id, _msg_time = await _latest_customer_message(phone, recipient)
            except Exception:
                pass

        await create_ai_alert(
            phone=phone, recipient=recipient, pushname=pushname,
            question=question, reason=reason,
            message_id=_msg_id, message_time=_msg_time)
        print(f"[通知人工] 已写入 AI 提醒：{phone} / {recipient} / {question[:60]!r} / id={_msg_id[:20]}")
    except Exception as e:
        print(f"[通知人工] 写提醒失败（不影响 AI）: {e}")


async def ensure_price_alert(phone: str, recipient: str) -> bool:
    try:
        text, _msgid, _t = await _latest_customer_message(phone, recipient)
        low = (text or "").lower()
        if not low or not any(k in low for k in _PRICE_KEYS):
            return False

        from dbmysql.caozuo import get_db_connection
        async with get_db_connection() as connection:
            async with connection.cursor() as cursor:
                await cursor.execute(
                    "SELECT id FROM ai_alert WHERE phone_number=%s "
                    "AND resolved=0 ORDER BY id DESC LIMIT 1", (phone,))
                if await cursor.fetchone():
                    return False

        await notify_human(phone=phone, reason="客户问价格/报价（系统兜底）",
                           question=text[:600], recipient=recipient)
        print(f"[提醒兜底] {phone} 问了价格，AI 没调 hand_off，已补一条提醒")
        return True
    except Exception as e:
        print(f"[提醒兜底] 失败（忽略）: {e}")
        return False


async def notify_pdf_sent(phone: str, recipient: str, filename: str) -> bool:
    try:
        from dbmysql.caozuo import get_db_connection
        async with get_db_connection() as connection:
            async with connection.cursor() as cursor:
                await cursor.execute(
                    "SELECT id FROM ai_alert WHERE phone_number=%s "
                    "AND resolved=0 ORDER BY id DESC LIMIT 1", (phone,))
                if await cursor.fetchone():
                    print(f"[PDF提醒] {phone} 已有未处理提醒，跳过")
                    return False

        await notify_human(
            phone=phone,
            reason="已给客户发送产品资料（PDF），请跟进",
            question=f"已发送资料：{filename}。请确认客户是否收到，并跟进需求。",
            recipient=recipient)
        print(f"[PDF提醒] {phone} 发资料后已补一条 AI 提醒（{filename}）")
        return True
    except Exception as e:
        print(f"[PDF提醒] 失败（忽略）: {e}")
        return False
