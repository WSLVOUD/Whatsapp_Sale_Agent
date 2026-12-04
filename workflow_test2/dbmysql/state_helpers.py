"""Phase 25 · 6003 客户状态辅助逻辑。

`customer_contact_states` 的建表/初始化由 6001 的启动迁移负责
（`common_func/client_data.py::ensure_contact_isolation_schema`）。
6003 只保留 recipient 解析，不再直接写 CRM 表。
"""


async def ensure_customer_contact_states():
    """兼容旧调用：表结构/初始数据由 6001 负责，6003 不再重复写。"""
    return None


async def resolve_recipient(phone: str, explicit: str = "") -> str:
    """Phase 28：无 recipient 时的解析链。

    顺序：显式 → inbound instance → customers.recipient →
    最近会话 → new_client.business_card；全部失败返回 ""，由调用方回退全局状态。
    只解析，不改变客户归属。
    """
    explicit = (explicit or "").strip()
    if explicit:
        return explicit
    try:
        from dbmysql.repositories import customer_state_aux_repository as _repo

        async def _valid(candidate: str) -> bool:
            return bool(candidate) and await _repo.has_customer_contact(phone, candidate)

        instance = await _repo.get_latest_inbound_instance(phone)
        if instance:
            from wa_send import WHATSAPP_ACCOUNTS
            want = instance[8:] if instance.startswith("instance") else instance
            for name, acc in WHATSAPP_ACCOUNTS.items():
                have = str((acc or {}).get("instance_id") or "")
                have = have[8:] if have.startswith("instance") else have
                if have and have == want and await _valid(name):
                    return name

        for candidate in (
            await _repo.get_primary_recipient(phone),
            await _repo.get_latest_conversation_recipient(phone),
            await _repo.get_business_card(phone),
        ):
            if await _valid(candidate):
                return candidate

        # 最后回退旧归属候选：唯一 owner 才使用，多 owner 不猜。
        owners = await _repo.list_owner_candidates(phone, 2)
        if len(owners) == 1:
            return owners[0]
    except Exception as e:
        print(f"解析 recipient 失败: {e}")
    return ""


# 兼容旧私有名
_ensure_customer_contact_states = ensure_customer_contact_states
_resolve_recipient = resolve_recipient
