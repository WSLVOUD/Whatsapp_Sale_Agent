"""CRM 内部写接口（Phase 7 · Batch 1）。

设计：
- 按业务语义拆分，不做万能写接口；
- 默认不自动重试（POST），仅幂等“设置状态”类允许调用方安全重试；
- 参数缺失/非法返回 `ok=false`，不静默成功；
- 保留原 6003 的归属校验、agent_mode 合法值、跟踪反馈需画像确认等规则；
- 可选内部令牌与只读接口一致。
"""
import hmac
import os
from typing import Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel
from config.settings import load_settings

crm_write_router = APIRouter(prefix="/internal/crm", tags=["CRM 内部写接口"])

# Phase 21 §6.2：业务用例走 Service，API 只做参数/响应适配。
from services.crm_write_service import CrmWriteError, CrmWriteService  # noqa: E402


def _check_token(token: Optional[str]) -> None:
    from common_func.internal_token import check_crm_token
    check_crm_token(token)


def _bad(reason: str) -> dict:
    return {"ok": False, "reason": reason}


class AiStateBody(BaseModel):
    phone_number: str
    recipient: str = ""
    enabled: int = 1


class AgentModeBody(BaseModel):
    phone_number: str
    recipient: str = ""
    mode: str


class FollowupBody(BaseModel):
    phone_number: str
    recipient: str = ""
    enabled: int = 1


class ProfileConfirmBody(BaseModel):
    phone_number: str
    confirmed: int = 1


class PinnedBody(BaseModel):
    phone_number: str
    recipient: str = ""
    pinned: int = 1


class ClientInfoBody(BaseModel):
    phone_number: str
    user_info: Optional[str] = None
    project_info: Optional[str] = None
    country: Optional[str] = None
    tool_mode: bool = True


class CustomerFieldsBody(BaseModel):
    phone_number: str
    email: Optional[str] = None
    company: Optional[str] = None
    pushname: Optional[str] = None
    project_info: Optional[str] = None
    country: Optional[str] = None


class SimplePhoneBody(BaseModel):
    phone_number: str


class ImagesBody(BaseModel):
    phone_number: str
    value: int = 0


class StateBody(BaseModel):
    phone_number: str
    state: int
    recipient: str = ""


class TransferBody(BaseModel):
    phone_number: str
    recipient: str
    state: int = 0


class StageBody(BaseModel):
    phone_number: str
    stage: int


class TakeoverBody(BaseModel):
    phone_number: str
    recipient: str
    action: str = "set"
    by: str = ""
    reason: str = "manual"


class ContactBody(BaseModel):
    phone_number: str
    recipient: str


class ProfileBody(BaseModel):
    phone_number: str
    profile_type: str = ""
    confidence: float = 0
    stage: str = ""
    concern: str = ""
    risk: str = ""
    next_action: str = ""
    reason: str = ""
    msg_count: Optional[int] = None


# ---------------- Phase 13 · Batch 1：6003 单表写 ----------------

class SentVideoBody(BaseModel):
    phone_number: str
    value: int


class VisitorVideoBody(BaseModel):
    phone_number: str
    value: int


class ProjectInfoBody(BaseModel):
    phone_number: str
    project_info: str


class EmailImageBody(BaseModel):
    phone_number: str
    image_path: str


class EmailArgsBody(BaseModel):
    phone_number: str
    order_args: str


class EmailRecordBody(BaseModel):
    phone_number: str
    recipient: Optional[str] = None


# ---------------- Phase 13 · Batch 2：customers / sales 展示字段 ----------------

class StarsBody(BaseModel):
    phone_number: str
    follow_lable: Optional[str] = None
    star_rating: Optional[str] = None
    remarks: Optional[str] = None
    recipient: Optional[str] = None


class PushnameBody(BaseModel):
    phone_number: str
    pushname: str


class CustomerInfoBatch2Body(BaseModel):
    phone_number: str
    email: Optional[str] = None
    company: Optional[str] = None
    pushname: Optional[str] = None
    project_info: Optional[str] = None
    country: Optional[str] = None


class ClientInfoBatch2Body(BaseModel):
    phone_number: str
    user_info: Optional[str] = None
    project_info: Optional[str] = None
    country: Optional[str] = None
    tool_mode: bool = False


class DealCustomerBody(BaseModel):
    phone_number: str
    recipient: str
    product: str = ""


class IfpCustomerBody(BaseModel):
    phone_number: str
    recipient: str
    pushname: str = ""


class EmailSummaryBody(BaseModel):
    phone_number: str
    data: Optional[dict] = None
    from_email: str = ""
    today: str = ""


# ---------------- Phase 14：剩余 CRM 写边界 ----------------

class CustomerCreateBody(BaseModel):
    phone_number: str
    recipient: str
    pushname: Optional[str] = None
    state: int = 0
    country: Optional[str] = None


class CustomerStateBody(BaseModel):
    phone_number: str
    state: int
    recipient: Optional[str] = None


class SalesRecordBody(BaseModel):
    phone_number: str
    pushname: str = ""
    recipient: str
    state: int = 0


@crm_write_router.post("/ai_state")
async def write_ai_state(body: AiStateBody,
                         x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    try:
        await CrmWriteService().set_ai_state(body.phone_number.strip(),
                                             body.recipient.strip(), body.enabled)
    except CrmWriteError as e:
        return _bad(e.reason)
    return {"ok": True}


@crm_write_router.post("/agent_mode")
async def write_agent_mode(body: AgentModeBody,
                           x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip() or body.mode not in (
            "turing", "followup", "post_deal", "activation"):
        return _bad("invalid_param")
    try:
        await CrmWriteService().set_agent_mode(body.phone_number.strip(),
                                               body.recipient.strip(), body.mode)
    except CrmWriteError as e:
        return _bad(e.reason)
    return {"ok": True}


@crm_write_router.post("/agent_mode_global")
async def write_agent_mode_global(body: AgentModeBody,
                                  x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip() or body.mode not in (
            "turing", "followup", "post_deal", "activation"):
        return _bad("invalid_param")
    try:
        await CrmWriteService().set_agent_mode_global(
            body.phone_number.strip(), body.mode)
    except CrmWriteError as e:
        return _bad(e.reason)
    return {"ok": True}


@crm_write_router.post("/followup_state_global")
async def write_followup_state_global(body: FollowupBody,
                                      x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    try:
        await CrmWriteService().set_followup_state_global(
            body.phone_number.strip(), body.enabled)
    except CrmWriteError as e:
        return _bad(e.reason)
    return {"ok": True}


@crm_write_router.post("/followup_state")
async def write_followup_state(body: FollowupBody,
                               x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    try:
        await CrmWriteService().set_followup_state(body.phone_number.strip(),
                                                   body.recipient.strip(),
                                                   body.enabled)
    except CrmWriteError as e:
        return _bad(e.reason)
    return {"ok": True}


@crm_write_router.post("/profile_confirm")
async def write_profile_confirm(body: ProfileConfirmBody,
                                x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    try:
        ok = await CrmWriteService().confirm_profile(body.phone_number.strip(),
                                                     body.confirmed)
    except CrmWriteError as e:
        return _bad(e.reason)
    return {"ok": ok}


@crm_write_router.post("/pinned")
async def write_pinned(body: PinnedBody,
                       x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    return {"ok": await repo.set_pinned(body.phone_number.strip(),
                                        body.recipient.strip(), body.pinned)}


@crm_write_router.post("/customer_info")
async def write_customer_info(body: ClientInfoBody,
                              x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    ok, msg = await repo.update_client_info(
        body.phone_number.strip(), body.user_info, body.project_info,
        body.country, body.tool_mode)
    return {"ok": bool(ok), "reason": msg}


@crm_write_router.post("/customer_fields")
async def write_customer_fields(body: CustomerFieldsBody,
                                x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    ok = await repo.update_customer_info(
        body.phone_number.strip(), body.email, body.company, body.pushname,
        body.project_info, body.country)
    return {"ok": bool(ok)}


@crm_write_router.post("/card")
async def write_card(body: SimplePhoneBody,
                     x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    return {"ok": await repo.set_business_card(body.phone_number.strip())}


@crm_write_router.post("/images")
async def write_images(body: ImagesBody,
                       x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    return {"ok": await repo.set_images(body.phone_number.strip(), body.value)}


@crm_write_router.post("/state")
async def write_state(body: StateBody,
                      x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    return {"ok": await repo.update_state(body.phone_number.strip(), body.state,
                                          body.recipient.strip())}


@crm_write_router.post("/transfer")
async def write_transfer(body: TransferBody,
                         x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip() or not body.recipient.strip():
        return _bad("invalid_param")
    # Phase 21 §6.2：交接是跨表业务用例，走 Service，不直接调用 Repository。
    from services.customer_transfer_service import CustomerTransferService
    try:
        return await CustomerTransferService().transfer_customer(
            body.phone_number.strip(), body.recipient.strip(), body.state)
    except Exception as e:
        print(f"[crm-write] transfer 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")


@crm_write_router.post("/post_deal_stage")
async def write_post_deal_stage(body: StageBody,
                                x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    return {"ok": await repo.set_post_deal_stage(body.phone_number.strip(), body.stage)}


@crm_write_router.post("/thanks_sent")
async def write_thanks_sent(body: SimplePhoneBody,
                            x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    return {"ok": await repo.mark_thanks_sent(body.phone_number.strip())}


@crm_write_router.post("/takeover")
async def write_takeover(body: TakeoverBody,
                         x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip() or not body.recipient.strip():
        return _bad("invalid_param")
    ok = await CrmWriteService().set_takeover(
        body.phone_number.strip(), body.recipient.strip(), body.action,
        body.by, body.reason)
    return {"ok": ok}


@crm_write_router.post("/contact")
async def write_contact(body: ContactBody,
                        x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip() or not body.recipient.strip():
        return _bad("invalid_param")
    from repositories import crm_write_repository as repo
    return {"ok": await repo.link_contact(body.phone_number.strip(),
                                          body.recipient.strip())}


@crm_write_router.post("/customer_profile")
async def write_customer_profile(body: ProfileBody,
                                 x_internal_token: Optional[str] = Header(default=None)):
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    if not body.profile_type and body.msg_count is None:
        return _bad("invalid_param")
    try:
        ok = await CrmWriteService().set_customer_profile(
            body.phone_number.strip(), body.profile_type, body.confidence,
            body.stage, body.concern, body.risk, body.next_action, body.reason,
            body.msg_count)
    except CrmWriteError as e:
        return _bad(e.reason)
    return {"ok": bool(ok)}


# ---------------- Phase 13 · Batch 1：6003 单表低风险字段写 ----------------
# 语义：单表单条写；`affected == 0` 表示未命中记录 / 值未变化，对应 6003 的 False。

@crm_write_router.post("/client_infos_email")
async def write_client_email(body: SimplePhoneBody,
                             x_internal_token: Optional[str] = Header(default=None)):
    """client_infos.email = 0（原 6003 update_client_email_by_phone）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    try:
        ok = await repo.update_client_email_by_phone(body.phone_number.strip())
    except Exception as e:
        print(f"[crm-write] client_infos_email 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return ({"ok": True, "affected": 1} if ok
            else {"ok": False, "reason": "not_found", "affected": 0})


@crm_write_router.post("/client_infos_images_incr")
async def write_client_images(body: SimplePhoneBody,
                              x_internal_token: Optional[str] = Header(default=None)):
    """client_infos.images = images + 1（原 6003 update_client_images_by_phone）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    try:
        ok = await repo.update_client_images_by_phone(body.phone_number.strip())
    except Exception as e:
        print(f"[crm-write] client_infos_images_incr 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return ({"ok": True, "affected": 1} if ok
            else {"ok": False, "reason": "not_found", "affected": 0})


@crm_write_router.post("/client_infos_sent_video")
async def write_client_sent_video(body: SentVideoBody,
                                  x_internal_token: Optional[str] = Header(default=None)):
    """client_infos.sent_video（原 6003 update_client_send_video）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    try:
        ok = await repo.update_client_sent_video(body.phone_number.strip(), body.value)
    except Exception as e:
        print(f"[crm-write] client_infos_sent_video 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return ({"ok": True, "affected": 1} if ok
            else {"ok": False, "reason": "not_found", "affected": 0})


@crm_write_router.post("/client_infos_visitor_video")
async def write_client_visitor_video(body: VisitorVideoBody,
                                     x_internal_token: Optional[str] = Header(default=None)):
    """client_infos.visitor_video（原 6003 update_visitor_video）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    try:
        ok = await repo.update_visitor_video(body.phone_number.strip(), body.value)
    except Exception as e:
        print(f"[crm-write] client_infos_visitor_video 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return ({"ok": True, "affected": 1} if ok
            else {"ok": False, "reason": "not_found", "affected": 0})


@crm_write_router.post("/client_infos_project_info")
async def write_client_project_info(body: ProjectInfoBody,
                                    x_internal_token: Optional[str] = Header(default=None)):
    """client_infos.project_info + time（原 6003 project_backfill._write）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    try:
        ok = await repo.write_client_project_info(body.phone_number.strip(),
                                                  body.project_info)
    except Exception as e:
        print(f"[crm-write] client_infos_project_info 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return {"ok": bool(ok)}


@crm_write_router.post("/email_manage_image_url")
async def write_email_image(body: EmailImageBody,
                            x_internal_token: Optional[str] = Header(default=None)):
    """email_manage.image_url（原 6003 update_email_images_by_phone）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    try:
        ok = await repo.update_email_images_by_phone(body.image_path,
                                                     body.phone_number.strip())
    except Exception as e:
        print(f"[crm-write] email_manage_image_url 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return ({"ok": True, "affected": 1} if ok
            else {"ok": False, "reason": "not_found", "affected": 0})


@crm_write_router.post("/email_manage_order_args")
async def write_email_args(body: EmailArgsBody,
                           x_internal_token: Optional[str] = Header(default=None)):
    """email_manage.order_args（原 6003 update_email_args_by_phone）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    try:
        ok = await repo.update_email_args_by_phone(body.order_args,
                                                   body.phone_number.strip())
    except Exception as e:
        print(f"[crm-write] email_manage_order_args 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return ({"ok": True, "affected": 1} if ok
            else {"ok": False, "reason": "not_found", "affected": 0})


@crm_write_router.post("/email_manage_record")
async def write_email_record(body: EmailRecordBody,
                             x_internal_token: Optional[str] = Header(default=None)):
    """email_manage 插入发送记录（原 6003 insert_email_record）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    try:
        ok = await repo.insert_email_record(body.phone_number.strip(), body.recipient)
    except Exception as e:
        print(f"[crm-write] email_manage_record 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return {"ok": bool(ok)}


@crm_write_router.post("/new_client_business_card")
async def write_business_card(body: SimplePhoneBody,
                              x_internal_token: Optional[str] = Header(default=None)):
    """new_client.business_card = customers.recipient（原 6003 同名函数）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    try:
        ok = await repo.update_client_business_card(body.phone_number.strip())
    except Exception as e:
        print(f"[crm-write] new_client_business_card 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return ({"ok": True, "affected": 1} if ok
            else {"ok": False, "reason": "not_found", "affected": 0})


# ---------------- Phase 13 · Batch 2：customers / sales 展示字段 ----------------
# 这些端点与 Batch 1 的现有端点语义不同（多写 sales / 补 @c.us / 多表原子写），
# 因此独立成 batch2 路径，不改动现有端点行为。

@crm_write_router.post("/customer_stars_batch2")
async def write_customer_stars_batch2(body: StarsBody,
                                      x_internal_token: Optional[str] = Header(default=None)):
    """sales（+ 负责人一致时 customers）的标签 / 星级 / 备注。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    try:
        ok = await repo.update_stars_by_phone_batch2(
            body.phone_number.strip(), body.follow_lable, body.star_rating,
            body.remarks, body.recipient)
    except Exception as e:
        print(f"[crm-write] customer_stars_batch2 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return {"ok": bool(ok)}


@crm_write_router.post("/customer_pushname_batch2")
async def write_customer_pushname_batch2(body: PushnameBody,
                                         x_internal_token: Optional[str] = Header(default=None)):
    """customers.pushname + pushname_source='manual'，并同步 sales。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    try:
        ok = await repo.update_pushname_by_phone_batch2(
            body.phone_number.strip(), body.pushname)
    except Exception as e:
        print(f"[crm-write] customer_pushname_batch2 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return {"ok": bool(ok)}


@crm_write_router.post("/customer_fields_batch2")
async def write_customer_fields_batch2(body: CustomerInfoBatch2Body,
                                       x_internal_token: Optional[str] = Header(default=None)):
    """customers 展示字段 + sales.project_info（原 6003 `update_customer_info`）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    try:
        ok = await repo.update_customer_info_batch2(
            body.phone_number.strip(), body.email, body.company, body.pushname,
            body.project_info, body.country)
    except Exception as e:
        print(f"[crm-write] customer_fields_batch2 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return {"ok": bool(ok)}


@crm_write_router.post("/customer_info_batch2")
async def write_customer_info_batch2(body: ClientInfoBatch2Body,
                                     x_internal_token: Optional[str] = Header(default=None)):
    """client_infos / sales 资料 + customers.country + 客户自报姓名。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    try:
        ok, reason = await repo.update_client_info_batch2(
            body.phone_number.strip(), body.user_info, body.project_info,
            body.country, body.tool_mode)
    except Exception as e:
        print(f"[crm-write] customer_info_batch2 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return {"ok": bool(ok), "reason": reason}


@crm_write_router.post("/customer_thanks_sent_batch2")
async def write_customer_thanks_sent_batch2(body: SimplePhoneBody,
                                            x_internal_token: Optional[str] = Header(default=None)):
    """customers.thanks_sent_at = NOW()（号码补 @c.us，与 6003 原逻辑一致）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    try:
        ok = await repo.mark_thanks_sent_batch2(body.phone_number.strip())
    except Exception as e:
        print(f"[crm-write] customer_thanks_sent_batch2 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return {"ok": bool(ok)}


@crm_write_router.post("/deal_customer_batch2")
async def write_deal_customer_batch2(body: DealCustomerBody,
                                     x_internal_token: Optional[str] = Header(default=None)):
    """成交客户落库（原 6003 `agent_repository.ensure_deal_customer`）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    try:
        ok = await repo.ensure_deal_customer_batch2(
            body.phone_number.strip(), body.recipient.strip(), body.product)
    except Exception as e:
        print(f"[crm-write] deal_customer_batch2 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return {"ok": bool(ok)}


@crm_write_router.post("/ifp_customer_batch2")
async def write_ifp_customer_batch2(body: IfpCustomerBody,
                                    x_internal_token: Optional[str] = Header(default=None)):
    """IFP「查 + 建」客户（原 6003 `ifp_agent.ensure_customer`）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    from repositories import crm_write_repository as repo
    try:
        result = await repo.ensure_ifp_customer_batch2(
            body.phone_number.strip(), body.recipient.strip(), body.pushname)
    except Exception as e:
        print(f"[crm-write] ifp_customer_batch2 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return {"ok": True, **result}


@crm_write_router.post("/email_summary_batch2")
async def write_email_summary_batch2(body: EmailSummaryBody,
                                     x_internal_token: Optional[str] = Header(default=None)):
    """邮件总结写 client_infos + customers（原 6003 `summarize_email_to_customer`）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    if not body.data or not str(body.data.get("details") or "").strip():
        return _bad("invalid_param")
    from repositories import crm_write_repository as repo
    try:
        merged = await repo.upsert_email_summary_batch2(
            body.phone_number.strip(), body.data, body.from_email, body.today)
    except Exception as e:
        print(f"[crm-write] email_summary_batch2 失败: {type(e).__name__}: {e}")
        return _bad("write_failed")
    return {"ok": True, "details": merged}


# ---------------- Phase 14：剩余 CRM 写边界 ----------------

@crm_write_router.post("/ensure_recipient_state")
async def write_ensure_recipient_state(body: ContactBody,
                                       x_internal_token: Optional[str] = Header(default=None)):
    """补共享业务员关系/状态并同步 new_client（原 6003 同名函数）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip() or not body.recipient.strip():
        return _bad("invalid_param")
    try:
        ok = await CrmWriteService().ensure_recipient_state(
            body.phone_number.strip(), body.recipient.strip())
    except CrmWriteError as e:
        return _bad(e.reason)
    return {"ok": bool(ok)}


@crm_write_router.post("/customer_ai_disable")
async def write_customer_ai_disable(body: ContactBody,
                                    x_internal_token: Optional[str] = Header(default=None)):
    """customers_contact_states.ai_state=0（原 6003 disable_ai_state）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip() or not body.recipient.strip():
        return _bad("invalid_param")
    try:
        await CrmWriteService().disable_customer_ai(body.phone_number.strip(),
                                                    body.recipient.strip())
    except CrmWriteError as e:
        return _bad(e.reason)
    return {"ok": True}


@crm_write_router.post("/customer_ai_force")
async def write_customer_ai_force(body: ContactBody,
                                  x_internal_token: Optional[str] = Header(default=None)):
    """customer_contact_states.ai_state=1（原 6003 force_ai_state）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip() or not body.recipient.strip():
        return _bad("invalid_param")
    try:
        await CrmWriteService().force_customer_ai(body.phone_number.strip(),
                                                  body.recipient.strip())
    except CrmWriteError as e:
        return _bad(e.reason)
    return {"ok": True}


@crm_write_router.post("/highseas_insert")
async def write_highseas_insert(body: ContactBody,
                                x_internal_token: Optional[str] = Header(default=None)):
    """客户进入公海（原 6003 insert_highseas）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip() or not body.recipient.strip():
        return _bad("invalid_param")
    try:
        ok = await CrmWriteService().move_to_highseas(body.phone_number.strip(),
                                                      body.recipient.strip())
    except CrmWriteError as e:
        return _bad(e.reason)
    return {"ok": bool(ok)}


@crm_write_router.post("/customer_create")
async def write_customer_create(body: CustomerCreateBody,
                                x_internal_token: Optional[str] = Header(default=None)):
    """插入 customers 记录（原 6003 insert_customer_record）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip() or not body.recipient.strip():
        return _bad("invalid_param")
    try:
        ok = await CrmWriteService().create_customer(
            body.phone_number.strip(), body.recipient.strip(), body.pushname,
            body.state, body.country)
    except CrmWriteError as e:
        return _bad(e.reason)
    return {"ok": bool(ok)}


@crm_write_router.post("/customer_state_multi")
async def write_customer_state_multi(body: CustomerStateBody,
                                     x_internal_token: Optional[str] = Header(default=None)):
    """按业务员更新客户状态，customers/sales/contact_states 一次 commit。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    try:
        ok = await CrmWriteService().update_customer_state(
            body.phone_number.strip(), body.state,
            (body.recipient or "").strip() or None)
    except CrmWriteError as e:
        return _bad(e.reason)
    return {"ok": bool(ok)}


@crm_write_router.post("/sales_record_insert")
async def write_sales_record_insert(body: SalesRecordBody,
                                    x_internal_token: Optional[str] = Header(default=None)):
    """插入 sales 记录（原 6003 insert_sales_record）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip() or not body.recipient.strip():
        return _bad("invalid_param")
    try:
        ok = await CrmWriteService().insert_sales_record(
            body.phone_number.strip(), body.pushname, body.recipient.strip(),
            body.state)
    except CrmWriteError as e:
        return _bad(e.reason)
    return {"ok": bool(ok)}


@crm_write_router.post("/legacy_state_sync")
async def write_legacy_state_sync(body: SimplePhoneBody,
                                  x_internal_token: Optional[str] = Header(default=None)):
    """把 contact_states 汇总回写 new_client（原 6003 `_sync_legacy_state`）。"""
    _check_token(x_internal_token)
    if not body.phone_number.strip():
        return _bad("no_identity")
    try:
        await CrmWriteService().sync_legacy_state(body.phone_number.strip())
    except CrmWriteError as e:
        return _bad(e.reason)
    return {"ok": True}
