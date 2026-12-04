"""Phase 25 · Follow System 数据访问门面（从 follow_system_service 抽出）。"""
from services.customer_admin_service import CustomerAdminService as _CustomerAdmin
from services.followup_service import FollowupService as _FollowupService


async def get_client_by_phone(*a, **k):
    return await _CustomerAdmin().get_client(*a, **k)


async def get_customer_by_sales(*a, **k):
    return await _CustomerAdmin().customer_by_sales(*a, **k)


async def update_state_by_phone(*a, **k):
    return await _CustomerAdmin().update_state(*a, **k)


async def get_highseas_by_phone(*a, **k):
    return await _CustomerAdmin().highseas_by_phone(*a, **k)


async def insert_highseas(*a, **k):
    try:
        return await _CustomerAdmin().insert_highseas(*a, **k)
    except TypeError as _e:
        # 兼容 6001 侧位置参数签名（调用方用 phone_number= 关键字）
        if "unexpected keyword argument 'phone_number'" in str(_e):
            _phone = k.pop("phone_number", a[0] if a else None)
            _recipient = k.pop("recipient", a[1] if len(a) > 1 else None)
            _a = tuple(x for x in a[2:]) if len(a) > 2 else ()
            return await _CustomerAdmin().insert_highseas(
                _phone, _recipient, *_a, **k)
        raise


async def update_pushname_by_phone(*a, **k):
    return await _CustomerAdmin().update_pushname(*a, **k)


async def get_sales_by_phone(*a, **k):
    return await _CustomerAdmin().sales_by_phone(*a, **k)


async def insert_sales_record(*a, **k):
    return await _CustomerAdmin().insert_sales_record(*a, **k)


async def update_stars_by_phone(*a, **k):
    return await _CustomerAdmin().update_stars(*a, **k)


async def update_customer_info(*a, **k):
    return await _CustomerAdmin().update_customer_info(*a, **k)


async def get_company_research(*a, **k):
    return await _CustomerAdmin().company_research(*a, **k)


async def set_ai_state(*a, **k):
    return await _CustomerAdmin().set_ai_state(*a, **k)


async def get_ai_state(*a, **k):
    return await _CustomerAdmin().get_ai_state(*a, **k)


async def insert_customer_record(*a, **k):
    return await _CustomerAdmin().insert_customer_record(*a, **k)


async def get_customer_state(*a, **k):
    return await _CustomerAdmin().customer_state(*a, **k)


async def get_customer_thanks_info(*a, **k):
    return await _CustomerAdmin().thanks_info(*a, **k)


async def mark_thanks_sent(*a, **k):
    return await _CustomerAdmin().mark_thanks_sent(*a, **k)


async def set_post_deal_stage(*a, **k):
    return await _CustomerAdmin().set_post_deal_stage(*a, **k)


async def set_takeover(*a, **k):
    return await _CustomerAdmin().set_takeover(*a, **k)


async def clear_takeover(*a, **k):
    return await _CustomerAdmin().clear_takeover(*a, **k)


async def get_user_info_by_phone(*a, **k):
    return await _CustomerAdmin().user_info_by_phone(*a, **k)


async def get_followup_flags(phone, recipient=None):
    return await _FollowupService().flags(phone, recipient)


async def set_followup_state(phone, enabled=1, recipient=None):
    return await _FollowupService().set_state(phone, enabled, recipient)


async def is_followup_enabled(phone, recipient=None):
    return await _FollowupService().is_enabled(phone, recipient)


async def set_profile_confirmed(phone, confirmed=1):
    return await _FollowupService().confirm_profile(phone, confirmed)


async def get_agent_mode(phone, recipient=None):
    return await _FollowupService().get_agent_mode(phone, recipient)


async def set_agent_mode(phone, mode, recipient=None):
    return await _FollowupService().set_agent_mode(phone, mode, recipient)


async def get_pinned(phone, recipient=None):
    return await _FollowupService().get_pinned(phone, recipient)


async def set_pinned(phone, pinned=1, recipient=None):
    return await _FollowupService().set_pinned(phone, pinned, recipient)
