"""跟进域 Repository（Phase 1 迁移中）。

已迁移（B5）：
- get_followup_flags
- set_profile_confirmed
- set_followup_state
- is_followup_enabled

Phase 13：`set_profile_confirmed` / `set_followup_state` 的写路径改走
6001 内部 API；仅“无唯一 recipient 时全局更新”的旧语义因 6001 不支持而保留直写。

不改 36 小时额度规则与跟踪反馈发送逻辑。
"""
import aiomysql
from aiomysql import Error

from typing import Optional

from dbmysql.repositories.base_repository import db

# Phase 15.7：默认使用进程级共享 CrmClient（测试仍可覆盖本模块变量）。
_CRM_CLIENT = None


def _get_crm_client():
    global _CRM_CLIENT
    if _CRM_CLIENT is None:
        from clients.crm_client import get_shared_crm_client
        _CRM_CLIENT = get_shared_crm_client()
    return _CRM_CLIENT


async def get_followup_flags(phone: str, recipient: Optional[str] = None):
    from dbmysql.state_helpers import _ensure_customer_contact_states, _resolve_recipient  # noqa: F401
    """
    读某个客户的「画像确认」和「跟踪反馈 AI」状态
    返回 {"profile_confirmed": 0/1, "followup_state": 0/1}
    没有记录时都返回 0
    """
    try:
        if not recipient:
            recipient = await _resolve_recipient(phone)
        if recipient:
            await _ensure_customer_contact_states()
            async with db() as connection:
                async with connection.cursor(aiomysql.DictCursor) as cursor:
                    await cursor.execute(
                        "SELECT n.profile_confirmed, s.followup_state "
                        "FROM (SELECT %s AS phone_number) p "
                        "LEFT JOIN new_client n "
                        "ON n.phone_number=p.phone_number "
                        "LEFT JOIN customer_contact_states s "
                        "ON s.phone_number=p.phone_number "
                        "AND s.recipient=%s",
                        (phone, recipient))
                    row = await cursor.fetchone() or {}
                    return {
                        "profile_confirmed": 1 if int(
                            row.get("profile_confirmed") or 0) else 0,
                        "followup_state": 1 if int(
                            row.get("followup_state") or 0) else 0,
                    }
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT profile_confirmed, followup_state FROM new_client "
                    "WHERE phone_number = %s", (phone,))
                row = await cursor.fetchone()
                if not row:
                    return {"profile_confirmed": 0, "followup_state": 0}
                return {
                    "profile_confirmed": 1 if int(row.get("profile_confirmed") or 0) else 0,
                    "followup_state": 1 if int(row.get("followup_state") or 0) else 0,
                }
    except Exception as e:
        print(f"查询跟踪反馈状态失败: {e}")
        return {"profile_confirmed": 0, "followup_state": 0}

async def set_profile_confirmed(phone: str, confirmed: int = 1):
    """业务员确认「AI 画像判断正确」（Phase 13：经 6001 `POST /internal/crm/profile_confirm`）。

    返回是否成功；CRM 调用失败/被拒绝一律返回 False，不向上抛。
    归属校验与老表回写由 6001 侧同语义的 repository 完成。
    """
    try:
        v = 1 if int(confirmed) else 0
        result = await _get_crm_client().set_profile_confirmed(phone, v)
        if not isinstance(result, dict):
            print(f"[crm-write] profile_confirm 响应非法: {phone}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] profile_confirm 被拒绝: {phone} "
                  f"reason={result.get('reason')}")
            return False
        print(f"画像确认已设置: {phone} -> {v}")
        return True
    except Exception as e:
        print(f"设置 profile_confirmed 失败（CRM 调用）: {type(e).__name__}: {e}")
        return False

async def set_followup_state(
    phone: str, enabled: int = 1, recipient: Optional[str] = None,
):
    from dbmysql.state_helpers import _ensure_customer_contact_states, _resolve_recipient
    """
    开关「跟踪反馈 AI」
    ⚠️ 只有画像已确认才能打开（防止业务员跳过确认直接用错话术）

    Phase 13：能确定唯一 recipient 时走 6001 `POST /internal/crm/followup_state`；
    6001 不支持“无 recipient 时全局更新所有负责人”的旧语义，
    因此解析不到唯一 recipient 时保留原直写分支。
    """
    try:
        v = 1 if int(enabled) else 0
        if not recipient:
            recipient = await _resolve_recipient(phone)
        if recipient:
            result = await _get_crm_client().set_followup_state(
                phone, recipient, v)
            if not isinstance(result, dict):
                print(f"[crm-write] followup_state 响应非法: {phone}/{recipient}")
                return False
            if not result.get("ok"):
                print(f"[crm-write] followup_state 被拒绝: {phone}/{recipient} "
                      f"reason={result.get('reason')}")
                return False
            print(f"跟踪反馈已设置: {phone}/{recipient} -> {v}")
            return True

        # 无唯一 recipient：兼容语义是全局更新 new_client + 该号码全部状态。
        # Phase25 CP4c：改由 6001 执行，6003 不再直接写 CRM 表。
        if v:
            flags = await get_followup_flags(phone, None)
            if not flags.get("profile_confirmed"):
                print(f"跟踪反馈开启被拒绝: {phone} 还没确认画像")
                return False
        result = await _get_crm_client().set_followup_state_global(phone, v)
        if not isinstance(result, dict) or not result.get("ok"):
            print(f"[crm-write] followup_state_global 被拒绝: {phone} "
                  f"reason={(result or {}).get('reason') if isinstance(result, dict) else result}")
            return False
        print(f"跟踪反馈已设置: {phone} -> {v} (global)")
        return True
    except Exception as e:
        print(f"设置 followup_state 失败: {e}")
        return False

async def is_followup_enabled(phone: str, recipient: Optional[str] = None) -> bool:
    """跟踪反馈 AI 是否对这个客户开启（成交后 Agent 用不到这个）"""
    flags = await get_followup_flags(phone, recipient)
    return bool(flags.get("followup_state"))
