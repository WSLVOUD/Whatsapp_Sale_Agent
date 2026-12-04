"""成交感谢信（Phase 7：从 api/follow_system 迁出）。"""
import asyncio
import os

from wa_send import (load_thanks_letter, has_whatsapp_account, WHATSAPP_ACCOUNTS)
from services.message_port import send_text as _port_send_text
from services.customer_admin_service import CustomerAdminService
from services.followup_service import FollowupService
from config.settings import load_settings

_DEFAULT_THANKS_LETTER = """Heartfelt Thanks for Your Valued Order

Dear Sir or Madam,

I hope this message finds you in great spirits and excellent health. On behalf of the entire team at ISEMC, I am writing to express our deepest gratitude for placing your recent order with us. Your trust and confidence in our products/services mean the world to us, and we are truly honored to have you as a valued partner.

Your decision to choose ISEMC did not only brighten our day but also reinforced our commitment to delivering exceptional quality, unmatched service, and an unparalleled customer experience. We strive to ensure that every aspect of our offerings meets or exceeds your expectations, and your order is a testament to the trust you have placed in us to do just that.

We understand that in today's diverse market, your choice is paramount. Therefore, we take pride in knowing that you have selected us from among the many options available. This encourages us to continue innovating, improving, and offering products/services that align perfectly with your needs and preferences.

As we process your order with the utmost care and attention to detail, please know that our customer support team is always at your service. Should you have any questions, require assistance, or need further information, do not hesitate to reach out. Your satisfaction and happiness are our top priorities, and we are here to ensure that your experience with us is nothing short of exceptional.

Furthermore, we would love to hear your feedback on our products/services. Your insights are invaluable in helping us grow and serve you better. Feel free to share your thoughts and suggestions anytime.

Once again, thank you for your order and for being a part of the ISEMC community. We look forward to continuing to serve you and building a long-lasting relationship filled with mutual satisfaction and success.

Warmest regards,
{salesperson_name}
ISEMC
"""


async def send_deal_thanks(phone: str, recipient: str = None):
    """给刚成交的客户发感谢信（每个客户只发一次）。"""
    ca = CustomerAdminService()
    try:
        info = await ca.thanks_info(phone)
        if info and info.get('thanks_sent_at'):
            return {"sent": False, "reason": "already_sent"}

        target = recipient or (info or {}).get('recipient')

        try:
            letter = load_thanks_letter(target)
        except Exception as _le:
            print(f"[感谢信] 模板文件读取失败（{_le}），改用内置默认文案")
            try:
                from wa_send import salesperson_display_name
                _name = salesperson_display_name(target)
            except Exception:
                _name = (str(target or "").split(".")[0] or "ISEMC")
                _name = _name[:1].upper() + _name[1:]
            letter = _DEFAULT_THANKS_LETTER.replace("{salesperson_name}", _name)

        if not has_whatsapp_account(target):
            print(f"[感谢信] {phone} 归属 {target}，该业务员没有 WhatsApp 账号，转手动")
            return {"sent": False, "reason": "no_account", "letter": letter}

        _oid = None
        try:
            from dbmysql.outbox import enqueue as _ob_enqueue
            _oid = await _ob_enqueue(
                instance=(WHATSAPP_ACCOUNTS.get(target) or {}).get("instance_id", ""),
                recipient=target, chat_id=phone, message_type="text",
                payload={"text": letter, "source": "thanks_letter"},
                business_action_id=f"thanks:{phone}:{target}", dispatch="inline")
        except Exception as _obe:
            print(f"[感谢信] Outbox 入队失败，停止发送: {_obe}")
            return {"sent": False, "reason": "outbox_unavailable"}
        ok, detail = await asyncio.to_thread(
            _port_send_text, target, phone, letter,
            f"thanks:{phone}:{target}")
        if _oid:
            try:
                from dbmysql.outbox import mark as _ob_mark
                _pid = str(detail or "")
                _pid = (_pid[3:].strip()
                        if _pid.startswith("ok:") and _pid != "ok:no_provider_id"
                        else "")
                await _ob_mark(
                    _oid, "accepted" if ok and _pid else ("unknown" if ok else "failed"),
                    provider_msg_id=_pid, error="" if _pid else str(detail or "")[:300])
            except Exception as _ome:
                print(f"[感谢信] Outbox 状态更新失败（忽略）: {_ome}")
        if ok:
            await ca.mark_thanks_sent(phone)
            return {"sent": True}
        return {"sent": False, "reason": "send_failed", "letter": letter,
                "detail": str(detail)[:200]}
    except Exception as e:
        print(f"[感谢信] 处理异常: {e}")
        return {"sent": False, "reason": "error", "detail": str(e)[:200]}


async def maybe_send_deal_thanks(phone: str, recipient: str = None):
    """只在成交客户或 IFP 账号选中售后 AI 时发感谢信。"""
    try:
        st = await FollowupService().customer_state(phone, recipient)
    except Exception as e:
        print(f"[感谢信] 读取状态失败，跳过: {e}")
        return {"sent": False, "reason": "error"}

    _ifp = {x.strip().lower()
            for x in (load_settings().ifp.recipients or "sam").split(",")
            if x.strip()}
    _is_ifp = (str(recipient or "")).strip().lower() in _ifp
    if st != 3 and not _is_ifp:
        return {"sent": False, "reason": "not_deal"}
    if st != 3 and _is_ifp:
        print(f"[感谢信] {phone} 不是成交状态，但属于 IFP 账号且业务员选了成交后 AI → 照发")
    return await send_deal_thanks(phone=phone, recipient=recipient)
