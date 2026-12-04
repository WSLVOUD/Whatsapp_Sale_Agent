"""客户跟进路由层（Phase 7 · Batch 5）。

仅保留路由、参数与响应；实现见 api/follow_system_runtime.py。
"""
from fastapi import APIRouter, Query, File, UploadFile, Form, HTTPException, Request, Depends
from fastapi.responses import JSONResponse
from typing import Optional
from api.internal_auth import require_internal_token

from dbmysql.pmodels import (  # noqa: F401
    NewChatNotification, NewCustomerNotification, SetStateRequest,
    CustomerStarsUpdate, UpdateCustomerInfoRequest, AutoClaimSettingsRequest,
)
from services.token_service import generate_token, verify_token  # noqa: F401

from services.follow_system_service import (  # noqa: F401
    mark_human_sent, _on_followup_enabled, set_ai_state, get_agent_mode,
    get_followup_flags, set_followup_state, kickoff_async, _force_ai_on,
    impl_set_state,
    impl_get_customer,
    impl_update_pushname,
    impl_read_owner,
    impl_manual_send,
    impl_read_ai_state,
    impl_write_ai_state,
    impl_read_followup_state,
    impl_confirm_profile,
    impl_read_pin,
    impl_write_pin,
    impl_write_followup_state,
    impl_set_stars,
    impl_create_customer,
    impl_get_mike,
    impl_take_over_customer,
    impl_get_highseas,
    impl_contact_history,
    impl_process_expireds,
    impl_text2img,
    impl_send_file,
    impl_is_online,
    impl_verify_token_endpoint,
    impl_notify_new_msg,
    impl_notify_new_customer,
    impl_create_alert,
    impl_voice_to_text,
    impl_get_media_file_name,
    impl_set_media_file_name,
    impl_update_client_info_endpoint,
    impl_read_company_research,
    impl_run_company_research,
    impl_purge_plans_api,
    impl_record_first_contact_api,
    impl_read_agent_mode,
    impl_write_agent_mode,
)

follow_router = APIRouter(
    prefix="/follower",  # 接口前缀
    tags=["客户跟进系统相关接口"],  # 接口文档分类标签
    responses={404: {"description": "Not found"}},  # 通用响应配置
)


@follow_router.post("/customer")
async def set_state(data: SetStateRequest):
    return await impl_set_state(data)

@follow_router.get("/customer")
async def get_customer(recipient: str=Query(..., description='业务员姓名'), state: int=Query(..., description='客户状态0 1 2')):
    return await impl_get_customer(recipient, state)

@follow_router.put("/customer")
async def update_pushname(phone: str=Query(..., description='客户电话'), pushname: str=Query(..., description='客户姓名')):
    return await impl_update_pushname(phone, pushname)

@follow_router.get("/owner")
async def read_owner(phone: str=Query(..., description='客户电话')):
    return await impl_read_owner(phone)

@follow_router.post("/manual_send", dependencies=[Depends(require_internal_token)])
async def manual_send(phone: str=Query(..., description='客户号码'), body: str=Query(..., description='消息内容'), recipient: str=Query('', description='当前业务账号'), quoted_msg_id: str=Query('', description='引用消息 id'), action_id: str=Query('', description='前端发送动作 ID（重试复用）')):
    return await impl_manual_send(phone, body, recipient, quoted_msg_id, action_id)

@follow_router.get("/ai_state")
async def read_ai_state(phone: str=Query(..., description='客户电话'), recipient: str=Query('', description='当前业务账号')):
    return await impl_read_ai_state(phone, recipient)

@follow_router.post("/ai_state")
async def write_ai_state(phone: str=Query(..., description='客户电话'), enabled: int=Query(..., description='1=恢复AI接入，0=暂停AI'), recipient: str=Query('', description='当前业务账号')):
    return await impl_write_ai_state(phone, enabled, recipient)

@follow_router.get("/followup_state")
async def read_followup_state(phone: str=Query(..., description='客户电话'), recipient: str=Query('', description='当前业务账号')):
    return await impl_read_followup_state(phone, recipient)

@follow_router.post("/profile_confirm")
async def confirm_profile(phone: str=Query(..., description='客户电话'), confirmed: int=Query(1, description='1=确认画像正确，0=取消确认')):
    return await impl_confirm_profile(phone, confirmed)

@follow_router.get("/pin")
async def read_pin(phone: str=Query(..., description='客户电话'), recipient: str=Query('', description='业务账号（置顶按业务员各自独立）')):
    return await impl_read_pin(phone, recipient)

@follow_router.post("/pin")
async def write_pin(phone: str=Query(..., description='客户电话'), pinned: int=Query(..., description='1=置顶，0=取消置顶'), recipient: str=Query('', description='业务账号（置顶按业务员各自独立）')):
    return await impl_write_pin(phone, pinned, recipient)

@follow_router.post("/followup_state")
async def write_followup_state(phone: str=Query(..., description='客户电话'), enabled: int=Query(..., description='1=开启跟踪反馈AI，0=关闭'), recipient: str=Query('', description='当前业务账号')):
    return await impl_write_followup_state(phone, enabled, recipient)

@follow_router.put("/customer_stars")
async def set_stars(update_data: CustomerStarsUpdate):
    return await impl_set_stars(update_data)

@follow_router.post("/new_customer", dependencies=[Depends(require_internal_token)])
async def create_customer(phone_number: str, pushname: str, recipient: str, state: int):
    return await impl_create_customer(phone_number, pushname, recipient, state)

@follow_router.get("/mike")
async def get_mike(phone_number: str=Query(..., description='客户电话')):
    return await impl_get_mike(phone_number)

@follow_router.post("/take_over")
async def take_over_customer(phone: str=Query(..., description='客户电话'), recipient: str=Query(..., description='挑走这个客户的业务员'), state: int=Query(0, description='落地状态，默认 0 跟进客户')):
    return await impl_take_over_customer(phone, recipient, state)

@follow_router.get("/highseas")
async def get_highseas(phone: str=Query(..., description='客户电话，对应一个公海客户')):
    return await impl_get_highseas(phone)

# ===== 自动捞起公海（Phase 36 v2：开关 + 每 24h 定时）=====
@follow_router.get("/public_sea/auto_claim/settings")
async def public_sea_auto_claim_settings(recipient: str=Query(..., description='业务员（当前视角账号）')):
    from services import public_sea_auto_claim
    return await public_sea_auto_claim.read_settings(recipient)

@follow_router.post("/public_sea/auto_claim/settings")
async def public_sea_auto_claim_save(data: AutoClaimSettingsRequest):
    from services import public_sea_auto_claim
    return await public_sea_auto_claim.save_settings(
        data.recipient, data.enabled, data.count, data.auto_activation)

@follow_router.get("/contact_history")
async def contact_history(phone: str=Query(..., description='客户电话')):
    return await impl_contact_history(phone)

@follow_router.get("/expireds")
async def process_expireds():
    return await impl_process_expireds()

@follow_router.post("/image")
async def text2img(prompt: str=Query(..., description='文字描述')):
    return await impl_text2img(prompt)

@follow_router.post("/media-file", dependencies=[Depends(require_internal_token)])
async def send_file(request: Request, token: str=Form(''), to: str=Form(...), instanceid: str=Form(''), sender_recipient: Optional[str]=Form(None), file: UploadFile=File(...), caption: Optional[str]=Form(None), auto_detect_type: bool=Form(True), file_type: Optional[str]=Form(None), use_url_for_video: bool=Form(True), action_id: Optional[str]=Form(None)):
    return await impl_send_file(request, token, to, instanceid, sender_recipient, file, caption, auto_detect_type, file_type, use_url_for_video, action_id)

@follow_router.get("/is_online")
async def is_online(recipient: str=Query(..., description='业务员姓名')):
    return await impl_is_online(recipient)

@follow_router.get("/verify_token")
async def verify_token_endpoint(token: str=Query(..., description='登录token')):
    return await impl_verify_token_endpoint(token)

@follow_router.post("/notify_new_msg", dependencies=[Depends(require_internal_token)])
async def notify_new_msg(data: NewChatNotification):
    return await impl_notify_new_msg(data)

@follow_router.post("/notify_new_customer", dependencies=[Depends(require_internal_token)])
async def notify_new_customer(data: NewCustomerNotification):
    return await impl_notify_new_customer(data)

@follow_router.post("/alert", dependencies=[Depends(require_internal_token)])
async def create_alert(phone: str=Query(..., description='客户电话'), recipient: str=Query('', description='提醒给哪个业务员'), question: str=Query('', description='提醒内容'), reason: str=Query('', description='原因')):
    return await impl_create_alert(phone, recipient, question, reason)

@follow_router.get("/voice_text")
async def voice_to_text(url: str=Query(..., description='语音文件的 URL'), phone: str=Query('', description='客户号码（可选，便于统计）')):
    return await impl_voice_to_text(url, phone)

@follow_router.get("/file_name")
async def get_media_file_name(url: str=Query(..., description='媒体 URL')):
    return await impl_get_media_file_name(url)

@follow_router.post("/file_name")
async def set_media_file_name(url: str=Query(..., description='媒体 URL'), filename: str=Query(..., description='原始文件名')):
    return await impl_set_media_file_name(url, filename)

@follow_router.post("/client_info", dependencies=[Depends(require_internal_token)])
async def update_client_info_endpoint(data: UpdateCustomerInfoRequest):
    return await impl_update_client_info_endpoint(data)

@follow_router.get("/company_research")
async def read_company_research(phone: str=Query(..., description='客户电话（带 @c.us）')):
    return await impl_read_company_research(phone)

@follow_router.post("/company_research")
async def run_company_research(phone: str=Query(..., description='客户电话（带 @c.us）'), company: str=Query('', description='公司名'), website: str=Query('', description='公司官网'), force: bool=Query(False, description='true 表示忽略已有结果强制重新搜索')):
    return await impl_run_company_research(phone, company, website, force)

@follow_router.post("/purge_plans")
async def purge_plans_api(force: int=Query(0, description='1=忽略周期立即清理')):
    return await impl_purge_plans_api(force)

@follow_router.post("/first_contact", dependencies=[Depends(require_internal_token)])
async def record_first_contact_api(phone: str=Query(...), recipient: str=Query(''), source: str=Query('whatsapp')):
    return await impl_record_first_contact_api(phone, recipient, source)

@follow_router.get("/agent_mode")
async def read_agent_mode(phone: str=Query(..., description='客户电话'), recipient: str=Query('', description='当前业务账号')):
    return await impl_read_agent_mode(phone, recipient)

@follow_router.post("/agent_mode")
async def write_agent_mode(phone: str=Query(..., description='客户电话'), mode: str=Query(..., description='turing / followup / activation / post_deal'), recipient: str=Query('', description='当前业务账号')):
    return await impl_write_agent_mode(phone, mode, recipient)

