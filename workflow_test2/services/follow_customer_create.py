"""Phase 25 · 新建客户/AI 强制开关（从 follow_system_service 抽出）。"""
import re

from services.follow_data_access import (
    get_sales_by_phone,
    insert_customer_record,
    insert_sales_record,
)


async def _disable_ai_for(phone: str, recipient: str) -> None:
    if not phone or not recipient:
        return
    try:
        from services.customer_owner_service import CustomerOwnerService
        await CustomerOwnerService().disable_ai(phone, recipient)
        print(f"[创建客户] {phone} / {recipient} 默认暂停 AI")
    except Exception as e:
        print(f"[创建客户] 写入 ai_state=0 失败（忽略）: {e}")


async def _force_ai_on(phone: str, recipient: str) -> bool:
    if not phone or not recipient:
        return False
    try:
        from services.customer_owner_service import CustomerOwnerService
        await CustomerOwnerService().force_ai_on(phone, recipient)
        print(f"[Agent切换] {phone}/{recipient} AI 已强制置为开启")
        return True
    except Exception as e:
        print(f"[Agent切换] 强制开启 AI 失败: {e}")
        return False


async def impl_create_customer(phone_number: str, pushname: str,
                               recipient: str, state: int):
    try:
        raw = (phone_number or "").strip()
        digits = re.sub(r"[^0-9]", "", raw.split("@")[0])
        if len(digits) < 6 or len(digits) > 20:
            return {"status": "failed", "message": f"电话号码不合法：{phone_number}"}
        normalized = digits + "@c.us"
        me = (recipient or "").strip()

        from services.customer_owner_service import CustomerOwnerService
        owner = await CustomerOwnerService().primary_recipient(normalized)

        if owner:
            if me and owner.lower() == me.lower():
                return {"status": "failed",
                        "message": "这个客户已经在你自己的列表里了，无需重复创建"}
            if me:
                await CustomerOwnerService().link_contact(normalized, me)
                print(f"[创建客户] {normalized} 已归 {owner}，加入 {me} 的协同关系")
                await _disable_ai_for(normalized, me)
                return {
                    "status": "success",
                    "message": f"该客户已归 {owner}，已加入你的客户列表（协同跟进，AI 默认暂停）",
                    "linked": True,
                    "owner": owner,
                }

        existing = await get_sales_by_phone(phone_number=normalized)
        if existing and not owner:
            ok = await insert_customer_record(
                phone_number=normalized, recipient=me,
                pushname=pushname, state=state)
            if ok:
                await _disable_ai_for(normalized, me)
            return {"status": "success" if ok else "failed",
                    "message": "成功建立（AI 默认暂停）" if ok else "写 customers 表失败"}

        await insert_sales_record(phone_number=digits, pushname=pushname,
                                  recipient=me, state=state)
        ok = await insert_customer_record(
            phone_number=normalized, recipient=me,
            pushname=pushname, state=state)
        if not ok:
            return {"status": "failed",
                    "message": "写 customers 表失败，请查看服务端日志"}
        await _disable_ai_for(normalized, me)
        return {"status": "success", "message": "成功建立（AI 默认暂停）"}
    except Exception as e:
        print(f"[创建客户] 失败: {type(e).__name__}: {e}")
        return {"status": "failed", "message": f"{type(e).__name__}: {e}"}
