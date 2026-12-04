"""Agent 编排的数据服务（Phase 6 · Batch 3）。

`api/myteam.py` 不再直接执行 SQL / 直接 import caozuo 的 CRM 函数；
本服务负责把 Repository 数据整理成 API 需要的形状。
"""
from __future__ import annotations

from typing import Optional


def _strip_role_prefix(txt: str) -> str:
    t = (txt or "").strip()
    if t.startswith("user:"):
        t = t[5:].strip()
    elif t.startswith("ai:"):
        t = t[3:].strip()
    return t


class AgentDataService:
    async def dialog_lines(self, phone: str, recipient: str, limit: int = 20) -> list[str]:
        from dbmysql.repositories import agent_repository as repo
        rows = await repo.dialog_rows(phone, recipient, limit)
        lines = []
        for r in reversed(rows):
            role = "客户" if (r.get("role") or "") == "user" else "AI"
            txt = _strip_role_prefix(r.get("chat") or "")
            if txt:
                lines.append(f"{role}: {txt[:300]}")
        return lines

    async def unresolved_alerts(self, phone: str, recipient: str,
                                limit: int = 6) -> list[dict]:
        from dbmysql.repositories import agent_repository as repo
        return await repo.unresolved_alerts(phone, recipient, limit)

    async def project_info_text(self, phone: str) -> str:
        from dbmysql.repositories import agent_repository as repo
        return await repo.project_info_text(phone)

    async def project_info_cn_cache(self, phone: str) -> Optional[dict]:
        from dbmysql.repositories import agent_repository as repo
        return await repo.project_info_cn_cache(phone)

    async def save_project_info_cn(self, phone: str, text: str, src_hash: str) -> None:
        from dbmysql.repositories import agent_repository as repo
        await repo.save_project_info_cn(phone, text, src_hash)

    async def save_customer_profile(self, phone: str, profile_type: str = "",
                                    stage: str = "", concern: str = "",
                                    risk: str = "", next_action: str = "",
                                    manual: int = 1) -> None:
        from dbmysql.repositories import agent_repository as repo
        await repo.save_customer_profile(
            phone, profile_type, stage, concern, risk, next_action, manual)

    async def ensure_deal_customer(self, phone: str, recipient: str,
                                   product: str) -> None:
        from dbmysql.repositories import agent_repository as repo
        await repo.ensure_deal_customer(phone, recipient, product)

    async def plan_steps(self, phone: str, recipient: str) -> list[dict]:
        from dbmysql.repositories import agent_repository as repo
        return await repo.plan_steps(phone, recipient)

    async def customer_recipient(self, phone: str) -> str:
        from dbmysql.repositories import agent_repository as repo
        return await repo.customer_recipient(phone)

    async def replied_since(self, phone: str, since) -> bool:
        from dbmysql.repositories import agent_repository as repo
        return await repo.count_user_messages_since(phone, since) > 0

    async def recent_user_chats(self, phone: str, limit: int = 120) -> list[str]:
        from dbmysql.repositories import agent_repository as repo
        return await repo.recent_user_chats(phone, limit)

    async def burst_user_chats(self, phone: str, limit: int) -> list[str]:
        from dbmysql.repositories import agent_repository as repo
        return await repo.burst_user_chats(phone, limit)

    async def record_first_contact(self, phone: str, recipient: str = "",
                                   source: str = "ai") -> bool:
        """返回 True 表示本次新插入；失败/已存在返回 False。"""
        from dbmysql.repositories import agent_repository as repo
        try:
            if not recipient:
                recipient = await repo.customer_recipient(phone)
            inserted, new_id = await repo.insert_first_contact(phone, recipient, source)
            if inserted:
                print(f"[建联] 首次接待({source}): {phone} -> {recipient} (id={new_id})")
                return True
            return False
        except Exception as e:
            print(f"[建联] 记录失败（不影响 AI）: {e}")
            return False

    async def update_alert_summary(self, alert_id: int, phone: str, recipient: str,
                                   summary: str) -> None:
        from dbmysql.repositories import agent_repository as repo
        await repo.update_alert_summary(alert_id, phone, recipient, summary)

    async def customer_product_project(self, phone: str) -> dict:
        from dbmysql.repositories import agent_repository as repo
        return await repo.customer_product_project(phone)

    async def last_user_message_time(self, phone: str):
        from dbmysql.repositories import agent_repository as repo
        return await repo.last_user_message_time(phone)

    async def company_research_table_data(self, phone: str):
        from dbmysql.repositories import agent_repository as repo
        return await repo.company_research_table_data(phone)

    async def conversation_chats(self, phone: str, recipient: str,
                                 limit: int = 40) -> list[str]:
        from dbmysql.repositories import agent_repository as repo
        rows = await repo.conversation_chat_rows(phone, recipient, limit)
        return [str(r.get("chat") or "") for r in rows]

    async def pending_step_count(self, phone: str, recipient: str) -> int:
        from dbmysql.repositories import agent_repository as repo
        return await repo.pending_step_count(phone, recipient)

    async def contact_history_rows(self, phone: str) -> list[dict]:
        from dbmysql.repositories import agent_repository as repo
        return await repo.contact_history_rows(phone)

    async def voice_text(self, url: str) -> str:
        from dbmysql.repositories import agent_repository as repo
        return await repo.voice_text(url)

    async def save_voice_text(self, url: str, phone: str, text: str,
                              provider: str) -> None:
        from dbmysql.repositories import agent_repository as repo
        await repo.save_voice_text(url, phone, text, provider)
