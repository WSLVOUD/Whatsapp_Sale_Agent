"""CRM 内部只读服务接口（Phase 3 · Task 3.7–3.10、3.14–3.15）。

设计约束（见 rebuild_phase3.md）：
- **只增不改**：不替换 `/client/card`、`/client/can_ai`、`/client/human_initiated`
  等旧接口，旧接口行为与字段保持原样。
- **只读优先**：本模块只提供查询；AI 状态/接管的写入仍走旧入口，
  避免在服务边界收敛阶段改变业务副作用。
- **失败不放大**：任何后端异常都返回 `ok=false` + 原因，不抛 500。
- **不猜身份**：`@lid`、群 ID、缺失号码一律返回未解析状态。
- 可选内部令牌：设置环境变量 `CRM_INTERNAL_TOKEN` 后，请求必须带
  `X-Internal-Token`，否则 401；未设置时保持与旧接口一致的开放行为。
"""
import hmac
import os
from typing import Optional

import aiomysql
from fastapi import APIRouter, Header, HTTPException
from config.settings import load_settings

crm_internal_router = APIRouter(prefix="/internal/crm", tags=["CRM 内部只读接口"])


def _check_token(token: Optional[str]) -> None:
    _sec = load_settings().security
    expected = _sec.crm_internal_token
    if not expected and _sec.crm_internal_token_required:
        raise HTTPException(status_code=503, detail="internal token not configured")
    if expected and not hmac.compare_digest((token or "").strip(), expected):
        raise HTTPException(status_code=401, detail="invalid internal token")


def _strict_user_or_service(token: Optional[str], authorization: Optional[str],
                            recipient: str) -> None:
    """Phase 10：严格模式下 owner_summary 只允许服务 Token 或本人/管理员。"""
    if not load_settings().security.crm_internal_auth_strict:
        _check_token(token)
        return
    expected = load_settings().security.crm_internal_token
    if expected and hmac.compare_digest((token or "").strip(), expected):
        return
    raw = (authorization or "").strip()
    if not raw.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="authentication required")
    from api.auth import decode_token
    payload = decode_token(raw.split(" ", 1)[1].strip())
    if not payload:
        raise HTTPException(status_code=401, detail="invalid token")
    if payload.get("role") == "admin":
        return
    if not recipient or payload.get("name") != recipient:
        raise HTTPException(status_code=403, detail="forbidden")


async def _customer_fetcher(candidate: str) -> Optional[dict]:
    """按候选号码查 customers 主档（只读）。"""
    from common_func.client_data import get_db_connection

    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT id, phone_number FROM customers "
                "WHERE BINARY phone_number=BINARY %s LIMIT 1", (candidate,))
            return await cur.fetchone()


def _envelope(ok: bool, **fields) -> dict:
    out = {"ok": bool(ok)}
    out.update(fields)
    return out


@crm_internal_router.get("/health")
async def health(x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    return {"ok": True, "service": "crm-internal", "phase": "3"}


@crm_internal_router.get("/identity")
async def identity(chat_id: str = "", phone_number: str = "", recipient: str = "",
                   x_internal_token: Optional[str] = Header(default=None)):
    """统一客户身份解析（Task 3.7）。

    入参兼容 ChatID / 裸号码 / `@c.us` / `@lid` / 群 ID。
    只解析 + 只读查库，不回写 `phone_number`，不做 `@lid` → 号码的推测转换。
    """
    _check_token(x_internal_token)
    raw = (chat_id or phone_number or "").strip()
    if not raw:
        return _envelope(False, reason="no_identity", resolution_status="missing")

    from services.customer_identity_service import resolve_identity

    try:
        ident = await resolve_identity(raw, _customer_fetcher,
                                       recipient=recipient or None)
    except Exception as e:  # DB 异常不放大
        print(f"[crm-internal] identity 失败: {type(e).__name__}: {e}")
        return _envelope(False, reason="lookup_failed", identity_status="unknown")

    data = ident.to_dict()
    data["ok"] = ident.resolution_status == "resolved"
    data["reason"] = "ok" if data["ok"] else ident.resolution_status
    return data


@crm_internal_router.get("/profile")
async def profile(phone_number: str = "", recipient: str = "",
                  x_internal_token: Optional[str] = Header(default=None)):
    """客户资料统一读取（Task 3.8）。只读，不触发任何写副作用。"""
    _check_token(x_internal_token)
    phone = (phone_number or "").strip()
    if not phone:
        return _envelope(False, reason="no_identity")

    from services.customer_service import CustomerService

    try:
        prof = await CustomerService().get_profile(phone)
    except Exception as e:
        print(f"[crm-internal] profile 失败: {type(e).__name__}: {e}")
        return _envelope(False, reason="lookup_failed")

    data = prof.to_dict()
    data["ok"] = True
    data["reason"] = "ok"
    data["requested_owner"] = recipient or ""
    return data


@crm_internal_router.get("/state")
async def state(phone_number: str = "", recipient: str = "",
                x_internal_token: Optional[str] = Header(default=None)):
    """AI 状态 + 接管状态统一读取（Task 3.9）。

    权威顺序沿用 Phase 2：states → new_client → 默认 1；异常按 0（fail-closed）。
    """
    _check_token(x_internal_token)
    phone = (phone_number or "").strip()
    if not phone:
        return _envelope(False, reason="no_identity", ai_state=0)

    from services.customer_state_service import CustomerStateService
    from repositories.customer_state_repository import resolve_recipient
    if not recipient:
        recipient = await resolve_recipient(phone)

    svc = CustomerStateService()
    try:
        ai = await svc.get_customer_ai_state(phone, recipient or None)
        takeover = (await svc.get_takeover_state(phone, recipient)
                    if recipient else None)
        mode = await svc.get_agent_mode(phone, recipient) if recipient else None
    except Exception as e:
        print(f"[crm-internal] state 失败: {type(e).__name__}: {e}")
        return _envelope(False, reason="lookup_failed", ai_state=0)

    return _envelope(
        True, reason="ok", ai_state=int(ai), recipient=recipient,
        taken_over=bool(takeover), takeover=takeover, agent_mode=mode,
    )


@crm_internal_router.get("/takeover")
async def takeover(phone_number: str = "", recipient: str = "",
                   x_internal_token: Optional[str] = Header(default=None)):
    """人工接管状态统一读取（Task 3.10）。只读，旧写入口不变。"""
    _check_token(x_internal_token)
    phone = (phone_number or "").strip()
    rec = (recipient or "").strip()
    if not phone or not rec:
        return _envelope(False, reason="no_identity")

    from services.customer_state_service import CustomerStateService

    try:
        row = await CustomerStateService().get_takeover_state(phone, rec)
    except Exception as e:
        print(f"[crm-internal] takeover 失败: {type(e).__name__}: {e}")
        return _envelope(False, reason="lookup_failed", takeover_unknown=True)

    return _envelope(True, reason="ok", taken_over=bool(row),
                     takeover=row, takeover_unknown=False)


@crm_internal_router.get("/agent_read")
async def agent_read(phone_number: str = "",
                     x_internal_token: Optional[str] = Header(default=None)):
    """Agent 工具只读 CRM 字段（Phase 6 · Batch 2）。

    仅返回 Agent 实际使用的窄字段，避免整表暴露。
    """
    _check_token(x_internal_token)
    phone = (phone_number or "").strip()
    if not phone:
        return _envelope(False, reason="no_identity")

    from repositories import agent_read_repository as repo

    try:
        client = await repo.client_row(phone)
        card = await repo.card_row(phone)
        customer = await repo.customer_row(phone)
    except Exception as e:
        print(f"[crm-internal] agent_read 失败: {type(e).__name__}: {e}")
        return _envelope(False, reason="lookup_failed")

    return _envelope(True, client=client, card=card, customer=customer)


@crm_internal_router.get("/business_states")
async def business_states(phones: str = "",
                          x_internal_token: Optional[str] = Header(default=None)):
    """批量读取客户业务状态（只读，供 Agent 提醒列表跳转）。"""
    _check_token(x_internal_token)
    items = [p.strip() for p in (phones or "").split(",") if p.strip()]
    if not items:
        return _envelope(True, states={})
    if len(items) > 200:
        items = items[:200]
    from repositories import agent_read_repository as repo
    try:
        states = await repo.business_states(items)
    except Exception as e:
        print(f"[crm-internal] business_states 失败: {type(e).__name__}: {e}")
        return _envelope(False, reason="lookup_failed")
    return _envelope(True, states=states)


@crm_internal_router.get("/owner_summary")
async def owner_summary(phone_number: str = "", recipient: str = "",
                        x_internal_token: Optional[str] = Header(default=None),
                        authorization: Optional[str] = Header(default=None)):
    """客户负责人摘要（Task 3.14/3.15）。

    多负责人返回 `owner_ambiguous=true`，**不擅自选一个**。
    本接口不读取、不修改 `sales_round`，与轮询分配无任何关系。
    """
    _strict_user_or_service(x_internal_token, authorization, (recipient or "").strip())
    phone = (phone_number or "").strip()
    if not phone:
        return _envelope(False, reason="no_identity")

    from services.customer_assignment_service import CustomerAssignmentService

    try:
        summary = await CustomerAssignmentService().get_summary(
            phone, recipient=(recipient or "").strip())
    except Exception as e:
        print(f"[crm-internal] owner_summary 失败: {type(e).__name__}: {e}")
        return _envelope(False, reason="lookup_failed")

    data = summary.to_dict()
    data["ok"] = True
    data["reason"] = "ok"
    return data


@crm_internal_router.get("/conversation_source")
async def conversation_source(phone_number: str, recipient: str = "",
                              from_me: bool = False, author: str = "",
                              event_type: str = "",
                              x_internal_token: Optional[str] = Header(default=None)):
    """会话来源标识（Phase 8 Batch 3）。

    返回 CUSTOMER_INITIATED / SALES_INITIATED / SYSTEM_INITIATED；
    状态读取失败返回 UNKNOWN，不做猜测。
    """
    _check_token(x_internal_token)
    if not (phone_number or "").strip():
        return _envelope(False, reason="no_identity")
    from services.inbound_source_service import classify

    try:
        data = await classify(phone_number.strip(), (recipient or "").strip(),
                              from_me=from_me, author=author,
                              event_type=event_type)
    except Exception as e:
        print(f"[crm-internal] conversation_source 失败: {type(e).__name__}: {e}")
        return _envelope(False, reason="lookup_failed")
    payload = {k: v for k, v in data.items() if k != "reason"}
    return _envelope(True, **payload, reason=data.get("reason") or "ok")
