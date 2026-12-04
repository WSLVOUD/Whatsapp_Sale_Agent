"""客户归属展示服务（Phase 2 · Task 2.15）。

只读聚合：身份、手机号、负责人、AI 状态、接管状态、业务状态。
不推测负责人；多负责人时显式标记 ambiguous，不擅自选一个。
"""
from dataclasses import asdict, dataclass


@dataclass
class CustomerSummary:
    phone: str
    phone_number: str = ""
    chat_id: str = ""
    identity_type: str = ""
    identity_status: str = ""
    owners: list[str] = None
    primary_owner: str = ""
    owner_ambiguous: bool = False
    ai_state: int = 0
    takeover: dict = None
    business_state: int = None
    in_highsea: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


class _DefaultBackend:
    async def owners(self, phone: str):
        from repositories import customer_assignment_repository as r
        return await r.list_owners(phone)

    async def ai_state(self, phone: str, recipient: str):
        from services.customer_state_service import CustomerStateService
        return await CustomerStateService().get_customer_ai_state(phone, recipient or None)

    async def takeover(self, phone: str, recipient: str):
        from services.customer_state_service import CustomerStateService
        return await CustomerStateService().get_takeover_state(phone, recipient)

    async def business_state(self, phone: str):
        from repositories import customer_assignment_repository as r
        return await r.get_business_state(phone)

    async def highsea(self, phone: str):
        from repositories import customer_assignment_repository as r
        return await r.is_in_highsea(phone)


class CustomerAssignmentService:
    def __init__(self, backend=None):
        self._backend = backend or _DefaultBackend()

    async def get_owners(self, phone: str) -> list[str]:
        try:
            return await self._backend.owners(phone)
        except Exception:
            return []

    async def get_summary(self, phone: str, recipient: str = "") -> CustomerSummary:
        from services.customer_identity_service import parse_identity

        ident = parse_identity(phone)
        owners = await self.get_owners(phone)
        primary = ""
        ambiguous = False
        if recipient:
            primary = recipient
        elif len(owners) == 1:
            primary = owners[0]
        elif len(owners) > 1:
            ambiguous = True
        try:
            ai = await self._backend.ai_state(phone, primary)
        except Exception:
            ai = 0
        try:
            takeover = await self._backend.takeover(phone, primary) if primary else None
        except Exception:
            takeover = None
        try:
            biz = await self._backend.business_state(phone)
        except Exception:
            biz = None
        try:
            hs = await self._backend.highsea(phone)
        except Exception:
            hs = False
        return CustomerSummary(
            phone=phone, phone_number=ident.phone, chat_id=ident.chat_id,
            identity_type=ident.identity_type, identity_status=ident.resolution_status,
            owners=owners, primary_owner=primary, owner_ambiguous=ambiguous,
            ai_state=int(ai or 0), takeover=takeover, business_state=biz, in_highsea=bool(hs))
