"""客户资料统一访问入口（Phase 2 · Task 2.6）。

原则：
- 只做编排与委托，不复制 SQL；底层仍走现有 6001 数据访问函数。
- 旧 API 的请求/响应、更新时机、归属关系不变。
- 后端可注入，便于测试；默认后端延迟导入，避免循环依赖。
"""
from dataclasses import asdict, dataclass, field
from typing import Any, Optional


@dataclass
class CustomerProfile:
    phone_number: str = ""
    customer_id: Optional[int] = None
    recipient: str = ""
    pushname: str = ""
    card: Optional[dict] = None
    ai_state: Optional[int] = None
    contacts: list[str] = field(default_factory=list)
    raw: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


class _DefaultBackend:
    """延迟导入现有 6001 函数，避免模块加载期依赖。"""

    async def query_client(self, phone: str):
        from common_func.client_data import query_client_by_phone
        return await query_client_by_phone(phone)

    async def query_card(self, phone: str):
        from common_func.client_data import query_card_by_phone
        return await query_card_by_phone(phone_number=phone)

    async def owner(self, phone: str):
        from common_func.client_data import get_recipient_by_phone
        return await get_recipient_by_phone(phone)

    async def ai_state(self, phone: str, recipient: Optional[str]):
        from common_func.client_data import get_ai_state
        return await get_ai_state(phone, recipient)

    async def pushname(self, phone: str, value: str, recipient: str = ""):
        from common_func.client_data import update_customer_pushname
        return await update_customer_pushname(phone, value, recipient)

    async def email(self, phone: str, value: str):
        # Phase 3 审计（Task 3.8）：现有 `update_client_email_by_phone(phone)` 只把
        # client_infos.email 置 0，并不写邮箱，语义与本方法不符。
        # 未经业务确认前不允许用错误语义“静默成功”。
        raise NotImplementedError(
            "legacy layer has no verified email write; use the existing API")

    async def card(self, phone: str, consultant: str = ""):
        from common_func.client_data import update_client_business_card
        return await update_client_business_card(phone, consultant)


class CustomerService:
    """客户资料读取/更新的唯一服务入口（逐步接入调用方）。"""

    def __init__(self, backend: Any = None):
        self._backend = backend or _DefaultBackend()

    async def get_profile(self, phone: str) -> CustomerProfile:
        client = await self._backend.query_client(phone) or {}
        card = await self._backend.query_card(phone) or {}
        owner = await self._backend.owner(phone) or ""
        ai = await self._backend.ai_state(phone, owner or None)
        return CustomerProfile(
            phone_number=phone,
            customer_id=client.get("id"),
            recipient=owner,
            pushname=client.get("pushname") or "",
            card=card or None,
            ai_state=ai,
            raw={"client": client, "card": card},
        )

    async def update_profile(self, phone: str, *, pushname: Optional[str] = None,
                             email: Optional[str] = None, recipient: str = "",
                             refresh_card: bool = False) -> bool:
        """只更新显式传入的字段；不改变原有更新顺序与时机。

        Phase 3 只接入**读取**；写入仍由旧 API（`/client/contact`、`/client/card` 等）
        执行，以保留原有业务校验与副作用。若被直接调用：
        - `pushname` 需要 `recipient`（旧函数本身就要求负责人）；
        - `email` 在旧层没有可信实现，明确拒绝而不是假装成功。
        """
        if email is not None:
            raise NotImplementedError(
                "email update is not supported by the unified service yet")
        ok = True
        if pushname is not None:
            # 兼容只接受两个参数的旧后端；真实后端 recipient 默认为空串
            if recipient:
                ok = bool(await self._backend.pushname(phone, pushname, recipient)) and ok
            else:
                ok = bool(await self._backend.pushname(phone, pushname)) and ok
        if refresh_card:
            if recipient:
                ok = bool(await self._backend.card(phone, recipient)) and ok
            else:
                ok = bool(await self._backend.card(phone)) and ok
        return ok

    async def get_owner(self, phone: str) -> str:
        return await self._backend.owner(phone) or ""

    async def get_state(self, phone: str, recipient: Optional[str] = None) -> dict:
        owner = recipient if recipient is not None else await self.get_owner(phone)
        return {"ai_state": await self._backend.ai_state(phone, owner or None),
                "recipient": owner or ""}
