"""6003 → 6001 的 CRM 内部 API Client（Phase 2 创建，Phase 3 · Task 3.11 完善）。

职责：6003 访问 CRM 服务的**唯一**客户端。
约定：
- 统一 Base URL / 超时 / 认证头 / 脱敏日志。
- GET 允许有限重试；POST 默认不重试（避免重复写入）。
- 错误分型：`CrmHttpError` / `CrmTimeoutError` / `CrmConnectionError` / `CrmJsonError`。
- 任何失败都**不能**被解释为“AI 允许”。
- 不把 token、API Key、客户手机号明文写进普通日志。
- 缺少身份信息时不补造身份，直接抛 `CrmIdentityError`。
"""
import os
import sys
import time
from typing import Any, Optional

import httpx

_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)


class CrmClientError(RuntimeError):
    """CRM 调用失败的基类。"""

    def __init__(self, message: str, *, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


class CrmHttpError(CrmClientError):
    """CRM 返回 4xx / 5xx。"""


class CrmTimeoutError(CrmClientError):
    """请求超时。"""


class CrmConnectionError(CrmClientError):
    """DNS / 连接失败等网络错误。"""


class CrmJsonError(CrmClientError):
    """响应不是合法 JSON，或结构不符合预期。"""


class CrmIdentityError(CrmClientError):
    """调用方缺少必要身份参数（不补造身份）。"""


def _mask(value: str) -> str:
    """日志脱敏：只保留后 4 位。"""
    if not value:
        return ""
    s = str(value)
    return "***" + s[-4:] if len(s) > 4 else "***"


class CrmClient:
    def __init__(self, base_url: Optional[str] = None, timeout: float = 5.0,
                 token: Optional[str] = None, internal_token: Optional[str] = None,
                 client: Optional[httpx.AsyncClient] = None,
                 transport: Optional[httpx.AsyncBaseTransport] = None):
        from config.settings import load_settings
        _s = load_settings()
        self.base_url = (base_url or _s.crm.base_url).rstrip("/")
        self.timeout = timeout
        self.token = token if token is not None else (_s.crm.internal_token or "")
        self.internal_token = (internal_token if internal_token is not None
                               else _s.crm.internal_token)
        if client is not None:
            self._client = client
        else:
            kwargs: dict = {"base_url": self.base_url, "timeout": timeout}
            if transport is not None:
                kwargs["transport"] = transport
            self._client = httpx.AsyncClient(**kwargs)

    def _headers(self) -> dict:
        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if self.internal_token:
            headers["X-Internal-Token"] = self.internal_token
        return headers

    async def close(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, *, params=None, json=None,
                       retries: int = 0) -> Any:
        attempt = 0
        while True:
            started = time.time()
            try:
                r = await self._client.request(method, path, params=params, json=json,
                                               headers=self._headers())
            except httpx.TimeoutException as e:
                if attempt < retries:
                    attempt += 1
                    continue
                print(f"[crm] {method} {path} timeout")
                raise CrmTimeoutError(f"timeout after {self.timeout}s") from e
            except httpx.HTTPError as e:
                if attempt < retries:
                    attempt += 1
                    continue
                print(f"[crm] {method} {path} conn_error {type(e).__name__}")
                raise CrmConnectionError(f"{type(e).__name__}") from e

            cost = int((time.time() - started) * 1000)
            print(f"[crm] {method} {path} -> {r.status_code} {cost}ms")
            if r.status_code >= 400:
                # 只有 5xx 才允许按 GET 的重试策略重试；4xx 是调用方问题，重试无意义
                if r.status_code >= 500 and attempt < retries:
                    attempt += 1
                    continue
                raise CrmHttpError(f"HTTP {r.status_code}",
                                   status_code=r.status_code)
            try:
                return r.json()
            except Exception as e:
                raise CrmJsonError("invalid json response") from e

    # ---------------- Phase 3 只读接口 ----------------

    async def health(self) -> dict:
        return await self._request("GET", "/internal/crm/health", retries=1)

    async def identity(self, chat_id: str, recipient: str = "") -> dict:
        if not (chat_id or "").strip():
            raise CrmIdentityError("missing chat_id")
        params = {"chat_id": chat_id}
        if recipient:
            params["recipient"] = recipient
        return await self._request("GET", "/internal/crm/identity",
                                   params=params, retries=1)

    async def profile(self, phone: str) -> dict:
        if not (phone or "").strip():
            raise CrmIdentityError("missing phone")
        return await self._request("GET", "/internal/crm/profile",
                                   params={"phone_number": phone}, retries=1)

    async def state(self, phone: str, recipient: str = "") -> dict:
        if not (phone or "").strip():
            raise CrmIdentityError("missing phone")
        params = {"phone_number": phone}
        if recipient:
            params["recipient"] = recipient
        return await self._request("GET", "/internal/crm/state",
                                   params=params, retries=1)

    async def takeover(self, phone: str, recipient: str) -> dict:
        if not (phone or "").strip() or not (recipient or "").strip():
            raise CrmIdentityError("missing phone or recipient")
        return await self._request("GET", "/internal/crm/takeover",
                                   params={"phone_number": phone,
                                           "recipient": recipient}, retries=1)

    async def owner_summary(self, phone: str, recipient: str = "") -> dict:
        if not (phone or "").strip():
            raise CrmIdentityError("missing phone")
        params = {"phone_number": phone}
        if recipient:
            params["recipient"] = recipient
        return await self._request("GET", "/internal/crm/owner_summary",
                                   params=params, retries=1)

    async def agent_read(self, phone: str) -> dict:
        """Agent 工具只读字段（client_infos / new_client / customers 窄字段）。"""
        if not (phone or "").strip():
            raise CrmIdentityError("missing phone")
        return await self._request("GET", "/internal/crm/agent_read",
                                   params={"phone_number": phone}, retries=1)

    async def business_states(self, phones: list[str]) -> dict:
        if not phones:
            return {}
        return await self._request("GET", "/internal/crm/business_states",
                                   params={"phones": ",".join(phones[:200])},
                                   retries=1)

    # ---------------- Phase 7 写接口（POST，不自动重试） ----------------

    async def set_ai_state(self, phone: str, recipient: str, enabled: int) -> dict:
        return await self._request("POST", "/internal/crm/ai_state", json={
            "phone_number": phone, "recipient": recipient, "enabled": int(enabled)})

    async def set_agent_mode(self, phone: str, recipient: str, mode: str) -> dict:
        return await self._request("POST", "/internal/crm/agent_mode", json={
            "phone_number": phone, "recipient": recipient, "mode": mode})

    async def set_agent_mode_global(self, phone: str, mode: str) -> dict:
        return await self._request("POST", "/internal/crm/agent_mode_global",
                                   json={"phone_number": phone, "mode": mode})

    async def set_followup_state_global(self, phone: str, enabled: int) -> dict:
        return await self._request("POST", "/internal/crm/followup_state_global",
                                   json={"phone_number": phone, "enabled": enabled})

    async def set_followup_state(self, phone: str, recipient: str, enabled: int) -> dict:
        return await self._request("POST", "/internal/crm/followup_state", json={
            "phone_number": phone, "recipient": recipient, "enabled": int(enabled)})

    async def set_profile_confirmed(self, phone: str, confirmed: int = 1) -> dict:
        return await self._request("POST", "/internal/crm/profile_confirm", json={
            "phone_number": phone, "confirmed": int(confirmed)})

    async def set_pinned(self, phone: str, recipient: str, pinned: int = 1) -> dict:
        return await self._request("POST", "/internal/crm/pinned", json={
            "phone_number": phone, "recipient": recipient, "pinned": int(pinned)})

    async def update_client_info(self, phone: str, user_info=None,
                                 project_info=None, country=None,
                                 tool_mode: bool = True) -> dict:
        return await self._request("POST", "/internal/crm/customer_info", json={
            "phone_number": phone, "user_info": user_info,
            "project_info": project_info, "country": country,
            "tool_mode": bool(tool_mode)})

    async def update_customer_fields(self, phone: str, **fields) -> dict:
        payload = {"phone_number": phone}
        payload.update({k: v for k, v in fields.items() if v is not None})
        return await self._request("POST", "/internal/crm/customer_fields",
                                   json=payload)

    async def set_business_card(self, phone: str) -> dict:
        return await self._request("POST", "/internal/crm/card",
                                   json={"phone_number": phone})

    async def set_images(self, phone: str, value: int = 0) -> dict:
        return await self._request("POST", "/internal/crm/images",
                                   json={"phone_number": phone, "value": int(value)})

    async def set_state(self, phone: str, state: int, recipient: str = "") -> dict:
        return await self._request("POST", "/internal/crm/state", json={
            "phone_number": phone, "state": int(state), "recipient": recipient})

    async def transfer(self, phone: str, recipient: str, state: int = 0) -> dict:
        return await self._request("POST", "/internal/crm/transfer", json={
            "phone_number": phone, "recipient": recipient, "state": int(state)})

    async def set_post_deal_stage(self, phone: str, stage: int) -> dict:
        return await self._request("POST", "/internal/crm/post_deal_stage", json={
            "phone_number": phone, "stage": int(stage)})

    async def mark_thanks_sent(self, phone: str) -> dict:
        return await self._request("POST", "/internal/crm/thanks_sent",
                                   json={"phone_number": phone})

    async def set_takeover(self, phone: str, recipient: str, by: str = "",
                           reason: str = "manual") -> dict:
        return await self._request("POST", "/internal/crm/takeover", json={
            "phone_number": phone, "recipient": recipient, "action": "set",
            "by": by or recipient, "reason": reason})

    async def clear_takeover(self, phone: str, recipient: str) -> dict:
        return await self._request("POST", "/internal/crm/takeover", json={
            "phone_number": phone, "recipient": recipient, "action": "clear"})

    async def link_contact(self, phone: str, recipient: str) -> dict:
        return await self._request("POST", "/internal/crm/contact", json={
            "phone_number": phone, "recipient": recipient})

    async def upsert_customer_profile(self, phone: str, profile_type: str = "",
                                      confidence: float = 0, stage: str = "",
                                      concern: str = "", risk: str = "",
                                      next_action: str = "", reason: str = "",
                                      msg_count=None) -> dict:
        return await self._request("POST", "/internal/crm/customer_profile", json={
            "phone_number": phone, "profile_type": profile_type,
            "confidence": float(confidence), "stage": stage,
            "concern": concern, "risk": risk, "next_action": next_action,
            "reason": reason, "msg_count": msg_count})

    # ---------------- Phase 13 · Batch 1：单表低风险字段写 ----------------

    async def update_client_email(self, phone: str) -> dict:
        """client_infos.email = 0。"""
        return await self._request("POST", "/internal/crm/client_infos_email",
                                   json={"phone_number": phone})

    async def incr_client_images(self, phone: str) -> dict:
        """client_infos.images = images + 1。"""
        return await self._request("POST", "/internal/crm/client_infos_images_incr",
                                   json={"phone_number": phone})

    async def set_client_sent_video(self, phone: str, value: int) -> dict:
        return await self._request("POST", "/internal/crm/client_infos_sent_video",
                                   json={"phone_number": phone, "value": int(value)})

    async def set_visitor_video(self, phone: str, value: int) -> dict:
        return await self._request("POST", "/internal/crm/client_infos_visitor_video",
                                   json={"phone_number": phone, "value": int(value)})

    async def write_project_info(self, phone: str, project_info: str) -> dict:
        """client_infos.project_info（UPDATE 未命中则 INSERT）。"""
        return await self._request("POST", "/internal/crm/client_infos_project_info",
                                   json={"phone_number": phone,
                                         "project_info": project_info})

    async def update_email_image(self, phone: str, image_path: str) -> dict:
        return await self._request("POST", "/internal/crm/email_manage_image_url",
                                   json={"phone_number": phone,
                                         "image_path": image_path})

    async def update_email_args(self, phone: str, order_args: str) -> dict:
        return await self._request("POST", "/internal/crm/email_manage_order_args",
                                   json={"phone_number": phone,
                                         "order_args": order_args})

    async def insert_email_record(self, phone: str, recipient=None) -> dict:
        return await self._request("POST", "/internal/crm/email_manage_record",
                                   json={"phone_number": phone,
                                         "recipient": recipient})

    async def set_business_card_recipient(self, phone: str) -> dict:
        """new_client.business_card = customers.recipient（缺省 AiMark）。"""
        return await self._request("POST", "/internal/crm/new_client_business_card",
                                   json={"phone_number": phone})

    # ---------------- Phase 13 · Batch 2：customers / sales 展示字段 ----------------

    async def update_customer_stars(self, phone: str, follow_lable=None,
                                    star_rating=None, remarks=None,
                                    recipient=None) -> dict:
        return await self._request("POST", "/internal/crm/customer_stars_batch2",
                                   json={"phone_number": phone,
                                         "follow_lable": follow_lable,
                                         "star_rating": star_rating,
                                         "remarks": remarks,
                                         "recipient": recipient})

    async def update_customer_pushname(self, phone: str, pushname: str) -> dict:
        return await self._request("POST", "/internal/crm/customer_pushname_batch2",
                                   json={"phone_number": phone,
                                         "pushname": pushname})

    async def update_customer_info_batch2(self, phone: str, email=None,
                                          company=None, pushname=None,
                                          project_info=None, country=None) -> dict:
        return await self._request("POST", "/internal/crm/customer_fields_batch2",
                                   json={"phone_number": phone, "email": email,
                                         "company": company,
                                         "pushname": pushname,
                                         "project_info": project_info,
                                         "country": country})

    async def update_client_info_batch2(self, phone: str, user_info=None,
                                        project_info=None, country=None,
                                        tool_mode: bool = False) -> dict:
        return await self._request("POST", "/internal/crm/customer_info_batch2",
                                   json={"phone_number": phone,
                                         "user_info": user_info,
                                         "project_info": project_info,
                                         "country": country,
                                         "tool_mode": bool(tool_mode)})

    async def mark_customer_thanks_sent(self, phone: str) -> dict:
        return await self._request("POST", "/internal/crm/customer_thanks_sent_batch2",
                                   json={"phone_number": phone})

    async def ensure_deal_customer(self, phone: str, recipient: str,
                                   product: str) -> dict:
        return await self._request("POST", "/internal/crm/deal_customer_batch2",
                                   json={"phone_number": phone,
                                         "recipient": recipient,
                                         "product": product})

    async def ensure_ifp_customer(self, phone: str, recipient: str,
                                  pushname: str = "") -> dict:
        return await self._request("POST", "/internal/crm/ifp_customer_batch2",
                                   json={"phone_number": phone,
                                         "recipient": recipient,
                                         "pushname": pushname})

    async def summarize_email_to_customer(self, phone: str, data: dict,
                                          from_email: str = "",
                                          today: str = "") -> dict:
        return await self._request("POST", "/internal/crm/email_summary_batch2",
                                   json={"phone_number": phone, "data": data,
                                         "from_email": from_email,
                                         "today": today})

    # ---------------- Phase 14：剩余 CRM 写边界 ----------------

    async def ensure_recipient_state(self, phone: str, recipient: str) -> dict:
        return await self._request("POST", "/internal/crm/ensure_recipient_state",
                                   json={"phone_number": phone,
                                         "recipient": recipient})

    async def disable_ai_state(self, phone: str, recipient: str) -> dict:
        return await self._request("POST", "/internal/crm/customer_ai_disable",
                                   json={"phone_number": phone,
                                         "recipient": recipient})

    async def force_ai_state(self, phone: str, recipient: str) -> dict:
        return await self._request("POST", "/internal/crm/customer_ai_force",
                                   json={"phone_number": phone,
                                         "recipient": recipient})

    async def insert_highseas(self, phone: str, recipient: str) -> dict:
        return await self._request("POST", "/internal/crm/highseas_insert",
                                   json={"phone_number": phone,
                                         "recipient": recipient})

    async def insert_customer_record(self, phone: str, recipient: str,
                                     pushname=None, state: int = 0,
                                     country=None) -> dict:
        return await self._request("POST", "/internal/crm/customer_create",
                                   json={"phone_number": phone,
                                         "recipient": recipient,
                                         "pushname": pushname,
                                         "state": int(state),
                                         "country": country})

    async def update_state_by_phone(self, state: int, phone: str,
                                    recipient=None) -> dict:
        return await self._request("POST", "/internal/crm/customer_state_multi",
                                   json={"phone_number": phone,
                                         "state": int(state),
                                         "recipient": recipient or ""})

    async def insert_sales_record(self, phone: str, pushname: str,
                                  recipient: str, state: int) -> dict:
        return await self._request("POST", "/internal/crm/sales_record_insert",
                                   json={"phone_number": phone,
                                         "pushname": pushname,
                                         "recipient": recipient,
                                         "state": int(state)})

    async def sync_legacy_state(self, phone: str) -> dict:
        return await self._request("POST", "/internal/crm/legacy_state_sync",
                                   json={"phone_number": phone})

    # ---------------- 旧接口（保持兼容） ----------------

    async def can_ai(self, phone: str, recipient: str = "") -> dict:
        params = {"phone_number": phone}
        if recipient:
            params["recipient"] = recipient
        return await self._request("GET", "/client/can_ai", params=params, retries=1)

    async def ai_allowed(self, phone: str, recipient: str = "") -> bool:
        """失败即 False；绝不把异常当允许。"""
        try:
            return bool((await self.can_ai(phone, recipient)).get("allow"))
        except CrmClientError:
            return False

    async def get_card(self, phone: str) -> dict:
        return await self._request("GET", "/client/card",
                                   params={"phone_number": phone}, retries=1)

    async def human_initiated(self, chat_id: str, recipient: str = "",
                              author: str = "") -> dict:
        return await self._request("POST", "/client/human_initiated",
                                   json={"ChatID": chat_id,
                                         "recipient": recipient,
                                         "author": author})

    async def resume_ai(self, chat_id: str, recipient: str = "") -> dict:
        return await self._request("POST", "/client/resume",
                                   json={"ChatID": chat_id,
                                         "recipient": recipient})

    def masked_base_url(self) -> str:
        return self.base_url


# ---------------- 进程级共享单例（Phase 15.7） ----------------
# 6003 里有 9 个模块级单例 + 3 个 service 各自 new CrmClient()。
# 每个 CrmClient 都会建一个 httpx.AsyncClient（本地实测建 SSLContext 约 1s），
# 分散创建既慢又容易泄漏连接。统一收口到这里，全进程复用同一实例。
_shared_client: Optional[CrmClient] = None


def get_shared_crm_client() -> CrmClient:
    """返回进程级共享 CrmClient；首次调用时创建。"""
    global _shared_client
    if _shared_client is None:
        _shared_client = CrmClient()
    return _shared_client


async def close_shared_crm_client() -> None:
    """关闭并释放共享 CrmClient（应用 lifespan shutdown 调用，幂等）。"""
    global _shared_client
    client = _shared_client
    _shared_client = None
    if client is not None:
        try:
            await client.close()
        except Exception as e:
            print(f"[crm] 共享客户端关闭失败（忽略）: {type(e).__name__}: {e}")


def reset_shared_crm_client() -> None:
    """测试辅助：丢弃共享实例引用（不关闭底层连接，避免跨事件循环问题）。"""
    global _shared_client
    _shared_client = None

