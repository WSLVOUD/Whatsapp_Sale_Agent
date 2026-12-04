"""Phase 25 · 客户 AI 状态（从 client_data 抽出）。"""
from typing import Optional

from common_func.client_data_utils import canonical_recipient


async def set_client_emoji(phone: str):
    try:
        from repositories.customer.customer_repository import CustomerRepository
        affected_rows = await CustomerRepository().set_emoji(phone)
        return affected_rows > 0
    except Exception as e:
        print(f"修改数据库失败: {e}")
        return False


async def sync_legacy_ai_state(phone: str) -> bool:
    try:
        from repositories import customer_state_repository as r
        await r.sync_legacy_ai(phone)
        print(f"[状态同步] {phone} → new_client ai_state 已同步")
        return True
    except Exception as e:
        print(f"[状态同步] 回写 new_client 失败（忽略）: {type(e).__name__}: {e}")
        return False


async def set_ai_state(phone: str, enabled: int,
                       recipient: Optional[str] = None):
    try:
        value = 1 if int(enabled) else 0
        if recipient:
            recipient = canonical_recipient(recipient)
            if not recipient:
                return False
            from repositories.customer_state_repository import set_contact_ai_if_linked
            if not await set_contact_ai_if_linked(phone, recipient, value):
                print(f"设置 ai_state 拒绝未关联联系人: {phone}/{recipient}")
                return False
            await sync_legacy_ai_state(phone)
            print(f"AI状态已设置: {phone}/{recipient} -> ai_state={value}")
            return True

        from repositories.customer_state_repository import set_legacy_ai_single_owner
        ok, owners = await set_legacy_ai_single_owner(phone, value)
        if not ok:
            print(f"设置 ai_state 拒绝：{phone} 有多个负责人 {owners}，必须指定 recipient（避免串号）")
            return False
        print(f"AI状态已设置: {phone} -> ai_state={value} (owners={owners})")
        return True
    except Exception as e:
        print(f"设置 ai_state 失败: {e}")
        return False


async def get_ai_state(phone: str, recipient: Optional[str] = None):
    try:
        if recipient:
            recipient = canonical_recipient(recipient)
        from services.customer_state_service import CustomerStateService
        return await CustomerStateService().get_customer_ai_state(phone, recipient)
    except Exception as e:
        print(f"查询 ai_state 失败（fail-closed）: {type(e).__name__}: {e}")
        return 0
