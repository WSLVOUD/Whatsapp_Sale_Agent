"""媒体发送与案例卡片（Phase 7：从 agent_runtime/executor 拆出）。"""
import asyncio
import json
import os
from config.settings import load_settings
import re
import time

import httpx
from fastapi import Query

from services.message_send_service import MessageSendService
from agent_runtime.models import RegenerateRequest
from agent_runtime.gates import deny_reason as _ai_gate_deny_reason
from agent_runtime.prompts.manager import PROMPTS
from agents_tools.sale_tool import CASE_VIDEO_ACCOUNTS, send_image_to_customer

def url_to_local_path(image_url: str) -> str:
    """将服务器URL转换为本地文件路径"""
    # URL: 由 IMAGE_PUBLIC_BASE 配置
    # 实际: /opt/nginx/images/1775703559_seedream_regenerated.jpg
    
    # 提取路径部分（去掉域名和端口）
    # 假设URL格式固定为：http://域名:端口/images/文件名
    local_path = image_url.replace(load_settings().storage.public_base, '/opt/nginx')
    
    return local_path


async def impl_regenerate_image(request: RegenerateRequest):
    """重新生成图片的API端点"""
    # 调用文生图函数
    result = await text2img_with_context(
        prompt=request.new_prompt,
        ChatID=request.chat_id
    )
    
    if result["success"]:
        # 发送新的审核邮件
        await send_approval_email(
            project_info=result["project_info"],
            img_link=result["img_link"],
            ChatID=request.chat_id,
            img_path=result["img_path"]
        )
        
        return {
            "success": True,
            "message": "图片已重新生成并发送审核邮件",
            "new_img_link": result["img_link"],
            "new_img_url": result["img_url"]
        }
    else:
        return {
            "success": False,
            "error": result.get("error", "生成图片失败")
        }


def _recipient_by_instance(instance: str) -> str:
    try:
        from wa_send import WHATSAPP_ACCOUNTS
        for r, a in WHATSAPP_ACCOUNTS.items():
            if isinstance(a, dict) and a.get("instance_id") == instance:
                return r
    except Exception:
        pass
    return ""


async def _gate_media(chat_id: str, recipient: str, instance: str = ""):
    """媒体发送前的统一闸门。返回 None 表示放行，否则返回要直接返回的响应。

    归属解析不到时**放行**：宁可保持原有发送行为，也不能因为映射缺失把
    正常客户的消息卡死。
    """
    recipient = (recipient or "").strip()
    if not recipient and instance:
        recipient = _recipient_by_instance(instance)
    if not recipient:
        print(f"[媒体闸门] 归属未知，放行 {chat_id}")
        return None
    _deny = await _ai_gate_deny_reason(chat_id, recipient)
    if not _deny:
        return None
    try:
        ai_gate.record(_deny, chat_id, recipient)
    except Exception:
        pass
    print(f"[媒体闸门] 拒绝 {chat_id}/{recipient}: {_deny}")
    return {"state": "skipped", "reason": _deny}


async def impl_send_ifp_case_video(ChatID: str, instance: str, token: str):
    """
    n8n 的「是否发案例视频」为真时调用（客户回消息了，且还没发过视频）。
    只发 1 个视频 + 一句说明，并写进聊天记录；重复调用会被去重表挡住。
    """
    try:
        from services.ifp_video_service import send_ifp_video

        recipient = ""
        try:
            recipient = await _AgentData().customer_recipient(ChatID)
        except Exception as _e:
            print(f"[IFP视频] 查归属失败（忽略）: {_e}")

        _skip = await _gate_media(ChatID, recipient, instance)
        if _skip:
            return _skip

        r = await send_ifp_video(ChatID, instance, token, recipient=recipient,
                                 reason="n8n 是否发案例视频")
        return {"state": r.get("state"), **r}
    except Exception as e:
        print(f"[IFP视频] 接口失败: {type(e).__name__}: {e}")
        return {"state": "failed", "reason": f"{type(e).__name__}: {e}"[:200]}


async def impl_send_case_video(ChatID: str, instance: str, token: str):
    # 生成/发送前先过闸门：n8n 直调时没有 can_ai，接管后不能再发媒体
    from agents_tools.sale_tool import CASE_VIDEO_ACCOUNTS as _CVA
    _rec = next(
        (r for r, a in _CVA.items()
         if isinstance(a, dict) and a.get("instance_id") == instance), "")
    _skip = await _gate_media(ChatID, _rec, instance)
    if _skip:
        return _skip

    videos = [
        {"name": "screen", "url": "https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/8/165793/8102784b924e27379d2ed180dd300412"},
        {"name": "client", "url": "https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/8/165793/4c59a68eb49f84dea459783b4642a992"}
    ]
    
    results = []
    from services.message_send_service import MessageSendRequest, MessageSendService

    try:
        for index, video in enumerate(videos):
            if index > 0:
                await asyncio.sleep(2)

            req = MessageSendRequest(
                phone=ChatID, recipient=_rec, message_type="video",
                media={"video": video["url"],
                       "filename": f"{video['name']}_case.mp4"},
                source="myteam_case_video",
                origin="myteam", sender_type="ai",
                action_id=f"myteam_video:{ChatID}:{video['name']}:{video['url']}",
                instance=instance, dispatch="inline")
            try:
                res = await MessageSendService().send(req, instance=instance)
            except Exception as _se:
                print(f"[案例视频] 发送异常 {video['name']}: {type(_se).__name__}: {_se}")
                results.append({"name": video["name"], "status_code": 0,
                                "response": f"{type(_se).__name__}: {_se}",
                                "success": False})
                continue

            ok = res.status in ("sent", "queued", "accepted", "duplicate")
            results.append({
                "name": video["name"],
                "status_code": 200 if ok else 0,
                "response": res.provider_id or res.reason or res.status,
                "success": ok,
            })

        failed_videos = [item for item in results if not item["success"]]
        if failed_videos:
            return {
                "state": "failed",
                "message": "Some videos failed to send",
                "results": results,
            }

        return {
            "state": "success",
            "message": "All videos sent successfully",
            "results": results,
        }
        
    except Exception as e:
        return {"state": "failed", "message": str(e), "results": results}


async def impl_send_case_card(ChatID: str, instance: str, token: str, name: str):
    from agent_runtime.executor import CASE_CARDS
    pics = CASE_CARDS.get(name)
    if not pics:
        print(f"[名片] 没有找到 {name!r} 的名片，可用: {list(CASE_CARDS)}")
        return {"state": "failed", "message": f"no card configured for {name!r}"}

    _recipient_map = {
        "Elian": "elian.zhu", "Ethan": "ethan.dai",
        "Flori": "flori.fan", "Johnny": "johnny", "Sam": "sam",
    }
    _recipient = _recipient_map.get(name, "")
    _skip = await _gate_media(ChatID, _recipient, instance)
    if _skip:
        return _skip

    from services.message_send_service import MessageSendRequest, MessageSendService
    tried = []
    for _idx, pic in enumerate(pics):
        pic = (pic or "").strip()
        if not pic:
            # 配置缺省时 CASE_CARDS 里可能有空串（例如未设置 SAM_BUSINESS_IMAGE_URL），
            # 不要拿去请求 Provider，直接换下一个候选。
            continue
        _fname = os.path.basename(pic.split("?")[0]) if re.search(
            r"\.[A-Za-z0-9]{1,5}$", pic.split("?")[0]) else f"{name.lower()}_business.jpg"
        req = MessageSendRequest(
            phone=ChatID, recipient=_recipient, message_type="image",
            media={"image": pic, "filename": _fname}, source="case_card", origin="myteam",
            sender_type="ai",
            action_id=f"case_card:{ChatID}:{name}:{_idx}",
            instance=instance, dispatch="inline")
        try:
            res = await MessageSendService().send(req, instance=instance)
        except Exception as e:
            tried.append(f"{pic} -> {type(e).__name__}: {e}")
            print(f"[名片] 请求异常，换下一个: {tried[-1]}")
            continue
        if res.status in ("sent", "queued", "duplicate"):
            print(f"[名片] {name} -> {ChatID} 发送成功，图片源: {pic} status={res.status}")
            return {"state": "success", "message": "image sent successfully", "url": pic}
        tried.append(f"{pic} -> {res.status}: {res.reason}")
        print(f"[名片] 图片源失败，换下一个: {tried[-1]}")

    return {
        "state": "failed",
        "message": "all image sources failed: " + " | ".join(tried)[:500],
        "tried": pics,
    }


async def impl_delete_message(msg_id: str, recipient: str = ""):
    """服务端代理 UltraMsg 撤回（Phase 9 Batch 9）。

    Phase 31：Provider 访问下沉到 integrations，本模块不拼 URL。
    """
    account = CASE_VIDEO_ACCOUNTS.get((recipient or "").strip())
    if not account:
        return {"ok": False, "state": "failed", "message": "no_account"}
    token = account.get("ultramsg_token", "")
    instance = account.get("instance_id", "")
    if not token or not instance or not (msg_id or "").strip():
        return {"ok": False, "state": "failed", "message": "invalid_param"}
    from integrations.ultramsg_client import delete_message
    ok, status, data, error = await asyncio.to_thread(delete_message, account, msg_id)
    if error:
        return {"ok": False, "state": "unknown", "message": error[:200]}
    if not ok:
        return {"ok": False,
                "state": "failed",
                "http_status": status, "response": data}
    # 及时落库：前端刷新后从 archive 拉取时仍能看到「已撤回」，
    # 不能只依赖浏览器 IndexedDB 的本地标记。
    revoked_rows = 0
    try:
        from dbmysql.repositories.connection_helpers import open_autocommit_connection
        from dbmysql.repositories.message_revocation_repository import mark_revoked
        conn = await open_autocommit_connection()
        try:
            revoked_rows = await mark_revoked(conn, msg_id, recipient)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        print(f"[撤回] Provider 已成功，但落库失败（不影响撤回）: {e}")
    return {"ok": True,
            "state": "success",
            "http_status": status, "response": data,
            "revoked_rows": revoked_rows}

