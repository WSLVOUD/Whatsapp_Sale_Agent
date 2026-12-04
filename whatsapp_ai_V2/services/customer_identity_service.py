"""客户身份统一解析服务（Phase 2 · Task 2.5）。

原则：
- 只解析，不猜测：`@lid`、群 ID、缺失/非法号码都返回明确的未解析状态。
- 先新增、后接入：现有入口保持不变，调用方可逐步改用本服务。
- 不依赖数据库：`resolve_identity` 通过注入的 `fetcher` 查询，便于测试与替换。
"""
from dataclasses import asdict, dataclass
from typing import Awaitable, Callable, Optional

USER_SUFFIX = "@c.us"
WA_NET_SUFFIX = "@s.whatsapp.net"
LID_SUFFIX = "@lid"
GROUP_SUFFIX = "@g.us"

Fetcher = Callable[[str], Awaitable[Optional[dict]]]


def normalize_digits(value: str) -> str:
    """保留数字，去掉 +、空格、横线、括号；非数字内容返回空串。"""
    if not value:
        return ""
    out = []
    for ch in str(value).strip():
        if ch.isdigit():
            out.append(ch)
        elif ch in "+- ()":
            continue
        else:
            return ""
    return "".join(out)


@dataclass(frozen=True)
class CustomerIdentity:
    raw: str = ""
    phone: str = ""
    phone_number: str = ""
    chat_id: str = ""
    customer_id: Optional[int] = None
    contact_id: Optional[str] = None
    identity_type: str = "unknown"
    resolution_status: str = "unresolved"

    def to_dict(self) -> dict:
        return asdict(self)


def parse_identity(raw: str, *, customer_id: Optional[int] = None,
                   contact_id: Optional[str] = None) -> CustomerIdentity:
    """把任意 ChatID/号码解析为统一身份对象（纯函数，不查库）。"""
    value = (raw or "").strip()
    if not value:
        return CustomerIdentity(raw="", identity_type="missing",
                                resolution_status="missing",
                                customer_id=customer_id, contact_id=contact_id)
    low = value.lower()

    if low.endswith(LID_SUFFIX):
        # @lid 是隐私 ID，不是手机号；未解析前不得当客户号码使用
        return CustomerIdentity(raw=value, chat_id=value, identity_type="lid",
                                resolution_status="unresolved_lid",
                                customer_id=customer_id, contact_id=contact_id)
    if low.endswith(GROUP_SUFFIX):
        return CustomerIdentity(raw=value, chat_id=value, identity_type="group",
                                resolution_status="unsupported_group",
                                customer_id=customer_id, contact_id=contact_id)

    for suffix in (USER_SUFFIX, WA_NET_SUFFIX):
        if low.endswith(suffix):
            digits = normalize_digits(value[: -len(suffix)])
            if not digits:
                return CustomerIdentity(raw=value, chat_id=value, identity_type="chat_id",
                                        resolution_status="invalid",
                                        customer_id=customer_id, contact_id=contact_id)
            return CustomerIdentity(raw=value, phone=digits, phone_number=digits,
                                    chat_id=value, identity_type="chat_id",
                                    resolution_status="unresolved",
                                    customer_id=customer_id, contact_id=contact_id)

    digits = normalize_digits(value)
    if not digits:
        return CustomerIdentity(raw=value, identity_type="invalid",
                                resolution_status="invalid",
                                customer_id=customer_id, contact_id=contact_id)
    return CustomerIdentity(raw=value, phone=digits, phone_number=digits,
                            chat_id=digits, identity_type="phone",
                            resolution_status="unresolved",
                            customer_id=customer_id, contact_id=contact_id)


def lookup_candidates(identity: CustomerIdentity) -> list[str]:
    """兼容旧数据：依次尝试原始 ChatID、裸号码、补 @c.us 的号码。"""
    cands: list[str] = []
    for v in (identity.chat_id, identity.phone, identity.phone_number,
              f"{identity.phone}{USER_SUFFIX}" if identity.phone else ""):
        if v and v not in cands:
            cands.append(v)
    return cands


def is_supported_customer_identity(raw: str) -> bool:
    """是否可作为客户号码写入（按 parse_identity 的结论，不再走旧路径）。

    @lid / 群 / 空值 / 非法号码 → False；@c.us、@s.whatsapp.net、纯数字 → True。
    """
    ident = parse_identity(raw)
    return (ident.identity_type in ("chat_id", "phone")
            and ident.resolution_status not in
            ("missing", "invalid", "unresolved_lid", "unsupported_group"))


async def resolve_identity(raw: str, fetcher: Fetcher, *,
                           recipient: Optional[str] = None) -> CustomerIdentity:
    """解析并查库确认 customer_id。

    fetcher(candidate) 返回客户记录 dict（需含 id/phone_number）或 None。
    多个候选命中不同 customer_id → ambiguous，不自动选择。
    """
    identity = parse_identity(raw, contact_id=recipient)
    if identity.resolution_status in ("missing", "invalid", "unsupported_group"):
        return identity
    if identity.resolution_status == "unresolved_lid":
        # 不猜测：@lid 只有被映射成真实号码后才能解析
        return identity

    hits = []
    for cand in lookup_candidates(identity):
        row = await fetcher(cand)
        if row:
            cid = row.get("id")
            if cid is not None and cid not in [h.get("id") for h in hits]:
                hits.append(row)

    if not hits:
        return identity
    if len(hits) > 1:
        return CustomerIdentity(**{**identity.to_dict(),
                                   "resolution_status": "ambiguous",
                                   "customer_id": None})
    row = hits[0]
    return CustomerIdentity(**{**identity.to_dict(),
                               "customer_id": row.get("id"),
                               "phone_number": row.get("phone_number") or identity.phone_number,
                               "resolution_status": "resolved"})
