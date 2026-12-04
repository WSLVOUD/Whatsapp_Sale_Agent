"""Agent 路由层（Phase 6 · Batch 3）。

仅保留 API 路由与参数处理；实现见 services/agent_runtime.py。
"""
from fastapi import APIRouter, Query, Request, Form, Depends
from typing import Optional

from api.internal_auth import require_internal_token
from agent_runtime.media import impl_delete_message

from agent_runtime import (  # noqa: F401
    AGENT_MAX_TURNS, POST_DEAL_HINT,
    _post_deal_stage_hint, _infer_bought_from_chat,
    _suggestions_impl, _record_first_contact,
    SalesRequest, MaliceRequest, RegenerateRequest,
    impl_send_to_customer,
    impl_regenerate_page,
    impl_regenerate_image,
    impl_list_alerts,
    impl_mark_alert_resolved,
    impl_mark_all_alerts_resolved,
    impl_alert_hint,
    impl_alert_summary,
    impl_alert_analyze,
    impl_project_info_cn,
    impl_get_customer_profile,
    impl_analyze_profile_now,
    impl_list_profile_types,
    impl_set_customer_profile,
    impl_post_deal_pending,
    impl_post_deal_start,
    impl_translate_text,
    impl_call_ds,
    impl_agent_outbox_send,
    impl_unified_send,
    impl_get_followup_plan,
    impl_should_send,
    impl_send_ifp_case_video,
    impl_send_case_video,
    impl_send_case_card,
    impl_gate_stats,
    impl_call_sales,
    impl_suggestions_post,
)

agents_router = APIRouter(
    prefix="/agents",  # 接口前缀
    tags=["ai相关接口"],  # 接口文档分类标签
    responses={404: {"description": "Not found"}},  # 通用响应配置
)


@agents_router.get("/send_image")
async def send_to_customer(chat_id: str=Query(..., description='客户ID'), img_link: str=Query(..., description='图片链接'), instance_id: str=Query(..., description='实例id'), token: str=Query('', description='token')):
    return await impl_send_to_customer(chat_id, img_link, instance_id, token)


@agents_router.post("/delete_message")
async def delete_message(msg_id: str=Query(..., description='消息ID'),
                         recipient: str=Query('', description='业务账号')):
    """服务端代理 UltraMsg 撤回；前端不再持有 UltraMsg token（Phase 9）。"""
    return await impl_delete_message(msg_id, recipient)

@agents_router.get("/regenerate_page")
async def regenerate_page(chat_id: str=Query(..., description='客户ID'), old_img_link: str=Query(..., description='原图片链接'), project_info: str=Query(..., description='项目信息')):
    return await impl_regenerate_page(chat_id, old_img_link, project_info)

@agents_router.post("/regenerate_image")
async def regenerate_image(request: RegenerateRequest):
    return await impl_regenerate_image(request)

@agents_router.get("/alerts")
async def list_alerts(recipient: str=Query(..., min_length=1, description='业务账号'), include_resolved: bool=Query(False), limit: int=Query(100)):
    return await impl_list_alerts(recipient, include_resolved, limit)

@agents_router.post("/alerts/resolve")
async def mark_alert_resolved(id: int=Query(..., description='提醒ID')):
    return await impl_mark_alert_resolved(id)

@agents_router.post("/alerts/resolve_all")
async def mark_all_alerts_resolved(recipient: str=Query(..., min_length=1, description='业务账号')):
    return await impl_mark_all_alerts_resolved(recipient)

@agents_router.get("/alerts/hint")
async def alert_hint(phone: str=Query(..., description='客户号码'), recipient: str=Query(..., min_length=1, description='业务账号'), question: str=Query('', description='客户原话')):
    return await impl_alert_hint(phone, recipient, question)

@agents_router.get("/alerts/summary")
async def alert_summary(phone: str=Query(..., description='客户号码'), recipient: str=Query(..., min_length=1, description='业务账号'), ai: bool=Query(True, description='是否用 AI 生成精简总结')):
    return await impl_alert_summary(phone, recipient, ai)

@agents_router.get("/alerts/analyze")
async def alert_analyze(phone: str=Query(..., description='客户号码'), recipient: str=Query(..., min_length=1, description='业务账号'), alert_id: int=Query(0, description='提醒ID（可选，用于缓存）')):
    return await impl_alert_analyze(phone, recipient, alert_id)

@agents_router.get("/project_info_cn")
async def project_info_cn(ChatID: str=Query(..., description='客户号码')):
    return await impl_project_info_cn(ChatID)

@agents_router.get("/customer_profile")
async def get_customer_profile(ChatID: str=Query(..., description='客户号码'), recipient: str=Query('', description='当前业务账号')):
    return await impl_get_customer_profile(ChatID, recipient)

@agents_router.post("/analyze_profile")
async def analyze_profile_now(ChatID: str=Query(..., description='客户号码'), force: int=Query(0, description='1=忽略最短间隔强制重判')):
    return await impl_analyze_profile_now(ChatID, force)

@agents_router.get("/profile_types")
async def list_profile_types():
    return await impl_list_profile_types()

@agents_router.post("/customer_profile")
async def set_customer_profile(ChatID: str=Query(..., description='客户号码'), profile_type: str=Query('', description='20 类之一的英文 key，空=不改'), stage: str=Query('', description='阶段'), concern: str=Query('', description='最关心'), risk: str=Query('', description='最大风险'), next_action: str=Query('', description='下一步'), manual: bool=Query(True, description='是否标记为人工指定')):
    return await impl_set_customer_profile(ChatID, profile_type, stage, concern, risk, next_action, manual)

@agents_router.get("/post_deal_pending")
async def post_deal_pending(ChatID: str=Query(..., description='客户号码')):
    return await impl_post_deal_pending(ChatID)

@agents_router.post("/post_deal_start")
async def post_deal_start(ChatID: str=Query(..., description='客户号码'), recipient: str=Query('flori.fan', description='归属业务员'), product: str=Query('LED', description='买的是什么：LED / LCD / IFP'), send_letter: bool=Query(False, description='是否真的发感谢信（测试号会失败）')):
    return await impl_post_deal_start(ChatID, recipient, product, send_letter)

@agents_router.post('/translate')
async def translate_text(text: str=Query(..., description='要翻译的原文'), to: str=Query('zh', description='目标语言：zh 中文 / en 英文')):
    return await impl_translate_text(text, to)

@agents_router.post('/doubao')
async def call_ds(latest_msg: str=Query(..., description='用户最新输入'), translate: Optional[bool]=False, target_lang: Optional[str]='en'):
    return await impl_call_ds(latest_msg, translate, target_lang)

@agents_router.post("/outbox_send", dependencies=[Depends(require_internal_token)])
async def agent_outbox_send(instance: str=Form(...), to: str=Form(...), text: str=Form(...), source: str=Form('n8n'), action_id: Optional[str]=Form(None)):
    return await impl_agent_outbox_send(instance, to, text, source, action_id)

@agents_router.post("/outbox_media", dependencies=[Depends(require_internal_token)])
async def agent_outbox_media(instance: str=Form(...), to: str=Form(...),
                             message_type: str=Form(...), media_url: str=Form(...),
                             filename: str=Form(""), caption: str=Form(""),
                             action_id: Optional[str]=Form(None)):
    """N8N 图片/视频/文档统一入口（Phase 27）。"""
    from agents_tools.accounts import CASE_VIDEO_ACCOUNTS
    from services.message_send_service import MessageSendRequest, MessageSendService
    msg_type = (message_type or "").strip().lower()
    recipient = next((r for r, a in CASE_VIDEO_ACCOUNTS.items()
                      if isinstance(a, dict) and a.get("instance_id") == instance), "")
    if not recipient:
        return {"ok": False, "reason": "unknown_instance"}
    if msg_type not in ("image", "video", "document"):
        return {"ok": False, "reason": "unsupported_message_type"}
    media = {msg_type: media_url}
    if msg_type == "document":
        media["filename"] = filename or "document.pdf"
    req = MessageSendRequest(
        phone=to, recipient=recipient, message_type=msg_type,
        content=caption or "", media=media, source="n8n_media",
        origin="n8n", sender_type="n8n", action_id=(action_id or ""),
        instance=instance, dispatch="inline")
    res = await MessageSendService().send(req, instance=instance)
    return res.to_dict()


@agents_router.post("/send", dependencies=[Depends(require_internal_token)])
async def unified_send(ChatID: Optional[str]=Query(None, description='客户号码'), text: Optional[str]=Query(None, description='要发送的文本'), source: str=Query('n8n', description='来源'), recipient: Optional[str]=Query(None, description='业务账号'), action_id: Optional[str]=Query(None, description='审批动作ID')):
    return await impl_unified_send(ChatID, text, source, recipient, action_id)

@agents_router.get("/followup_plan")
async def get_followup_plan(ChatID: str=Query(..., description='客户号码'), recipient: str=Query(..., description='当前业务账号')):
    from agent_runtime.composition import build_ports
    return await impl_get_followup_plan(ChatID, recipient, build_ports())

@agents_router.post("/should_send", dependencies=[Depends(require_internal_token)])
async def should_send(ChatID: str, text: str):
    return await impl_should_send(ChatID, text)

@agents_router.post("/ifp_video", dependencies=[Depends(require_internal_token)])
async def send_ifp_case_video(ChatID: str, instance: str, token: str):
    return await impl_send_ifp_case_video(ChatID, instance, token)

@agents_router.post('/video', dependencies=[Depends(require_internal_token)])
async def send_case_video(ChatID: str, instance: str, token: str):
    return await impl_send_case_video(ChatID, instance, token)

@agents_router.post('/image', dependencies=[Depends(require_internal_token)])
async def send_case_card(ChatID: str, instance: str, token: str, name: str):
    return await impl_send_case_card(ChatID, instance, token, name)

@agents_router.get("/gate_stats")
async def gate_stats():
    return await impl_gate_stats()

@agents_router.post('/sales')
async def call_sales(body: SalesRequest):
    from agent_runtime.composition import build_ports
    return await impl_call_sales(body, ports=build_ports())

@agents_router.post('/Malice')
async def suggestions_post(body: MaliceRequest):
    from agent_runtime.composition import build_ports
    return await impl_suggestions_post(body, ports=build_ports())

