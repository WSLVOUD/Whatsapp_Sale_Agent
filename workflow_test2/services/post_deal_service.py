"""成交后流程话术与品类判断（Phase 6 · Batch 3）。

从 `api/myteam.py` 抽离的纯函数：不访问数据库、不发送消息。
"""
from __future__ import annotations


def stage_hint(stage: int, bought: str = "") -> str:
    """成交后流程的「阶段目标」——只告诉 AI 这一轮要完成什么，不给示例话术。

    0 = 收货确认；1 = 品类拓展；2 = 转介绍铺垫；3 = 转介绍正式开口；9 = 结束。
    IFP 没有品类拓展：0 → 2 → 3 → 9。
    """
    if stage == 0:
        return (
            "**Step 0, arrival check**\n"
            "Goal: confirm that the delivery and installation went smoothly. Use the check-in method: delete every "
            "sentence about your own intentions, feelings or what you care about, then keep one question about the "
            "customer's screen or display and one simple offer to help. Do not turn it into a speech, do not make the customer "
            "prove your work, and do not ask for a finished photo. "
            "If the customer reports a problem, drop the whole flow, own it, "
            "ask for a photo, and call tool hand_off."
        )

    if bought == "ifp" and stage in (1, 2, 3):
        if stage in (1, 2):
            return (
                "**IFP customer, referral warm up, no product upsell**\n"
                "Goal: warm up the referral idea. Do NOT mention LED, LCD or any other product line. "
                "Do NOT ask for a contact and do NOT mention the reward yet."
            )
        return (
            "**IFP customer, formal referral ask**\n"
            "Goal: make the referral ask a natural next step. Build it from their experience, then word of "
            "mouth and referrals, then ask if they feel the same, then suggest recommending a friend next time. "
            "State the benefit to them and that it also helps you. Keep it light, no long speech, no pressure. "
            "Say that we DO have a reward for a referral that works out, but never say what it is. "
            "If they ask what the reward is, give one neutral line and call tool hand_off. "
            "Never promise a specific reward and never say there is no reward. "
            "If they decline or it does not fit, drop it and do not ask again."
        )

    if stage == 1:
        if bought == "both":
            item = "No other product line to offer. Skip this step."
        elif bought == "led":
            item = "Mention our LCD video wall at series level only, no price, no parameters."
        elif bought == "lcd":
            item = "Mention our LED display at series level only, no price, no parameters."
        else:
            item = "Mention LED and LCD at series level only, no price, no parameters."
        return (
            "**Step 1, the other product line**\n"
            f"Goal: {item} If the customer shows interest, call tool hand_off. "
            "If they say no, accept it and move on. Do not mention referrals yet."
        )

    if stage == 2:
        return (
            "**Step 2, referral warm up only**\n"
            "Goal: warm up the referral idea without asking for a contact and without mentioning the reward. "
            "If they say something is wrong, drop the referral idea completely and fix it first. "
            "If they are not interested, do not force it."
        )

    if stage == 3:
        return (
            "**Step 3, the one formal referral ask**\n"
            "Goal: make the referral ask a natural next step. Build it from their experience, then word of "
            "mouth and referrals, then ask if they feel the same, then suggest recommending a friend next time. "
            "State the benefit to them and that it also helps you. Keep it light, no long speech, no pressure. "
            "Say that we DO have a reward for a referral that works out, "
            "but never say what it is: no amount, no percentage, no gift, no discount, no commission, no free month.\n"
            "If they ask what the reward is, give one neutral line (\"our team will confirm the details once "
            "it goes through\") and call tool hand_off. Never promise an amount and never say there is no reward.\n"
            "If they can introduce someone, call tool hand_off. If they decline or it does not fit, drop it and do not ask again."
        )

    if stage == 9:
        return (
            "**Finished**\n"
            "All after-deal steps are finished. Do not bring up other product lines or referrals again. "
            "Only answer what the customer asks."
        )

    return ""


def detect_bought_product(project_info: str = "", products: str = "") -> str:
    """粗略判断客户买的是 LED / LCD / BOTH / IFP。"""
    txt = f"{project_info or ''} {products or ''}".lower()

    has_led = any(k in txt for k in ("led", "tw11", "tw21", "tw31", "p2.", "p3.", "p4."))
    has_lcd = any(k in txt for k in ("lcd", "video wall", "video-wall"))
    has_ifp = any(k in txt for k in (
        "ifp", "interactive flat", "omni", "smart board",
        "smartboard", "smart-board", "interactive panel",
        "flat panel", "whiteboard", "meeting board"))

    if has_ifp and not has_led and not has_lcd:
        return "ifp"
    if has_led and has_lcd:
        return "both"
    if has_lcd:
        return "lcd"
    if has_led:
        return "led"
    return ""


async def get_stage(phone: str) -> int:
    from dbmysql.repositories import customer_repository as _repo
    return await _repo.get_post_deal_stage(phone)


async def set_stage(phone: str, stage: int) -> bool:
    from services.agent_crm_service import AgentCrmService
    return await AgentCrmService().set_post_deal_stage(phone, stage)


def infer_product_from_chats(chats) -> str:
    """从客户消息判断品类（Phase 6：从 myteam 抽离）。"""
    txt = " ".join(str(c or "") for c in chats).lower()
    if not txt:
        return ""
    if any(k in txt for k in ("ifp", "smart board", "smartboard", "smart-board",
                              "interactive panel", "smart interactive", "whiteboard",
                              "meeting board", "智能会议", "智能平板")):
        return "ifp"
    led = sum(txt.count(k) for k in (
        "led ", "led屏", "led display", "led screen", "outdoor led"))
    lcd = txt.count("lcd") + txt.count("video wall")
    if led and lcd:
        return "both"
    if lcd and lcd >= led:
        return "lcd"
    if led:
        return "led"
    return ""
