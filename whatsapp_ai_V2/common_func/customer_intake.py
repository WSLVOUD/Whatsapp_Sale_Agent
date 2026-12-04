"""入站客户自动建档（Phase 34 修复）。

新客户第一条消息到达时：
1. 确保 customers/customer_contacts 有记录（含 @lid 隐私号）；
2. 从 UltraMsg /contacts/contact 拉取 WhatsApp 昵称（pushname）并写入；
3. 拉取失败不影响入库。
"""
from __future__ import annotations


async def _lookup_pushname(recipient: str, chat_id: str) -> str:
    try:
        from common_func.ultramsg_provider import get_account, lookup_contact_async
        account = get_account(recipient)
        if not account or not account.get("instance"):
            return ""
        data = await lookup_contact_async(
            account["instance"], account.get("token", ""), chat_id)
        if not isinstance(data, dict):
            return ""
        for key in ("pushname", "name", "pushName", "notify"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:70]
        # UltraMsg 偶尔把资料放在 return/data 下
        for parent in ("return", "data", "contact"):
            sub = data.get(parent)
            if isinstance(sub, dict):
                for key in ("pushname", "name", "pushName", "notify"):
                    value = sub.get(key)
                    if isinstance(value, str) and value.strip():
                        return value.strip()[:70]
    except Exception as exc:  # noqa: BLE001
        print(f"[建档] 查询 WhatsApp 昵称失败（忽略）: {type(exc).__name__}: {exc}")
    return ""


async def ensure_inbound_customer(user_id: str, recipient: str,
                                  fallback_name: str = "") -> str:
    """确保入站客户已建档；返回 sync_to_customers 的结果字符串。"""
    phone = (user_id or "").strip()
    if not phone or "@g.us" in phone.lower():
        return "skipped"
    pushname = (fallback_name or "").strip()
    if not pushname:
        pushname = await _lookup_pushname(recipient or "", phone)
    try:
        from common_func.customer_sync import sync_to_customers
        result = await sync_to_customers(phone, recipient, "", pushname or None)
        if result in ("created", "linked", "updated"):
            print(f"[建档] 入站自动建档 {phone}/{recipient}: {result} "
                  f"pushname={pushname!r}")
        return result
    except Exception as exc:  # noqa: BLE001
        print(f"[建档] 入站自动建档失败（忽略）: {type(exc).__name__}: {exc}")
        return "error"
