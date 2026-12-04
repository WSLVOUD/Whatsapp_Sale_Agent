"""人工 CRM 操作的统一入口（Phase 6 · Batch 4）。

`api/follow_system.py` 不再直接 import `dbmysql.caozuo` 的业务函数；
统一经本服务访问 Repository。
"""
from __future__ import annotations


class CustomerAdminService:
    async def get_client(self, phone: str):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.get_client_by_phone(phone)

    async def customer_by_sales(self, recipient: str, state: int):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.get_customer_by_sales(recipient, state)

    async def update_state(self, state: int, phone: str, recipient=None):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.update_state_by_phone(state, phone, recipient)

    async def highseas_by_phone(self, phone: str):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.get_highseas_by_phone(phone)

    async def insert_highseas(self, phone: str, recipient: str):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.insert_highseas(phone, recipient)

    async def update_pushname(self, phone: str, pushname: str):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.update_pushname_by_phone(phone, pushname)

    async def sales_by_phone(self, phone: str):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.get_sales_by_phone(phone)

    async def insert_sales_record(self, phone: str, pushname: str,
                                  recipient: str, state: int):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.insert_sales_record(phone, pushname, recipient, state)

    async def update_stars(self, *args, **kwargs):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.update_stars_by_phone(*args, **kwargs)

    async def update_customer_info(self, *args, **kwargs):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.update_customer_info(*args, **kwargs)

    async def company_research(self, phone: str):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.get_company_research(phone)

    async def set_ai_state(self, phone: str, enabled: int, recipient=None):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.set_ai_state(phone, enabled, recipient)

    async def get_ai_state(self, phone: str, recipient=None):
        from services.crm_state_service import CrmStateService
        return await CrmStateService().ai_state(phone, recipient)

    async def insert_customer_record(self, *args, **kwargs):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.insert_customer_record(*args, **kwargs)

    async def customer_state(self, phone: str, recipient=None):
        from services.followup_service import FollowupService
        return await FollowupService().customer_state(phone, recipient)

    async def thanks_info(self, phone: str):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.get_customer_thanks_info(phone)

    async def mark_thanks_sent(self, phone: str):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.mark_thanks_sent(phone)

    async def user_info_by_phone(self, phone: str):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.get_user_info_by_phone(phone)

    async def set_post_deal_stage(self, phone: str, stage: int):
        from services import post_deal_service
        return await post_deal_service.set_stage(phone, stage)

    async def set_takeover(self, *args, **kwargs):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.set_takeover(*args, **kwargs)

    async def clear_takeover(self, phone: str, recipient: str):
        from dbmysql.repositories import customer_repository as _repo
        return await _repo.clear_takeover(phone, recipient)
