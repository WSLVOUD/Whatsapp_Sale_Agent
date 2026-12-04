"""Phase 25 · 文件上传发送（从 follow_system_service 抽出）。"""
import asyncio
import base64
import os
import re
import shutil
import uuid
from typing import Optional
from urllib.parse import urlparse

from fastapi import File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from config.settings import load_settings

_U = load_settings().upload
_S = load_settings()
_EXT_RE = re.compile(r"^\.[A-Za-z0-9]{1,10}$")


def safe_stored_media_name(original_name: str) -> str:
    """给落盘/对外 URL 用的安全文件名：uuid + 白名单扩展名。

    客户原文件名可能包含中文、空格、?、#、& 等字符。旧实现把它直接拼进 URL，
    例如 `docker启动.txt` 会变成 `..._docker??.txt`：`?` 被当成 query 分隔符，
    UltraMsg 拉到的路径被截断，最终表现为「没有返回真实消息 ID」。
    原文件名仍单独放进 filename 参数/数据库，用于客户侧显示。
    """
    ext = os.path.splitext(original_name or "")[1].lower()
    if not _EXT_RE.match(ext):
        ext = ""
    return f"{uuid.uuid4().hex}{ext}"


def resolve_media_public_base(configured: str, brochure_base: str = "") -> str:
    """选 UltraMsg 能访问的媒体公网前缀。

    生产漏配 VIDEO_PUBLIC_BASE 时会落到默认 127.0.0.1，UltraMsg 在云端
    拉不到本机地址。此时用已配置的 BROCHURE_BASE 的 origin 补 /video，
    并在日志里明确告警，避免再次静默发失败。
    """
    base = (configured or "").strip().rstrip("/")
    host = (urlparse(base).hostname or "").lower()
    if host not in ("127.0.0.1", "localhost", ""):
        return base
    fallback = (brochure_base or "").strip().rstrip("/")
    p = urlparse(fallback)
    fb_host = (p.hostname or "").lower()
    if p.scheme and p.netloc and fb_host not in ("127.0.0.1", "localhost", ""):
        resolved = f"{p.scheme}://{p.netloc}/video"
        print(f"[media-file] WARNING 媒体公网前缀未配置/指向本机，"
              f"改用 {resolved}（请配置 VIDEO_PUBLIC_BASE）")
        return resolved
    if base:
        print(f"[media-file] WARNING 媒体公网前缀仍指向本机: {base}，"
              f"UltraMsg 无法访问，请配置 VIDEO_PUBLIC_BASE")
    return base


async def impl_send_file(
    request: Request,
    token: str = Form(''),
    to: str = Form(...),
    instanceid: str = Form(''),
    sender_recipient: Optional[str] = Form(None),
    file: UploadFile = File(...),
    caption: Optional[str] = Form(None),
    auto_detect_type: bool = Form(True),  # 是否自动检测文件类型
    file_type: Optional[str] = Form(None),  # 手动指定文件类型
    use_url_for_video: bool = Form(True),  # 视频是否使用URL方式（推荐）
    action_id: Optional[str] = Form(None),  # 前端发送动作 ID（重试复用）
):
    """
    上传并发送文件到WhatsApp
    
    参数:
        token: Ultramsg API token
        to: 接收方号码（格式：8613527840476@c.us）
        instanceid: Ultramsg实例ID
        file: 要上传的文件
        caption: 文件描述（可选）
        auto_detect_type: 是否自动根据扩展名检测文件类型
        file_type: 手动指定文件类型（document/image/video）
        use_url_for_video: 视频是否使用URL方式发送（推荐启用）
    """
    from services import follow_system_service as _fs
    # 账号表只有一个真相源：wa_send.WHATSAPP_ACCOUNTS。
    # follow_system_service 在 Phase 25 拆分后不再 re-export 它，
    # 以前这里取 _fs.WHATSAPP_ACCOUNTS 会直接 AttributeError → 500。
    from wa_send import WHATSAPP_ACCOUNTS
    NGINX_VIDEO_DIR = _fs.NGINX_VIDEO_DIR
    BASE_URL = resolve_media_public_base(_fs.BASE_URL, _S.media.brochure_base)
    get_file_type_by_extension = _fs.get_file_type_by_extension
    _sniff_file_type = _fs._sniff_file_type
    _send_media_via_service = _fs._send_media_via_service
    _insert_sent_file_row = _fs._insert_sent_file_row
    _recipient_from_internal_token = _fs._recipient_from_internal_token
    mark_human_sent = _fs.mark_human_sent

    # Phase 27：DRY_RUN 下不得向 Provider 上传媒体。
    try:
        from services.send_mode import is_dry_run
        if is_dry_run():
            print(f"[media-file] DRY_RUN，跳过 Provider 上传与发送: {to}")
            return JSONResponse(status_code=200, content={
                "success": True, "dry_run": True,
                "message": "DRY_RUN：未上传、未发送"})
    except Exception:
        pass

    # Phase 9：前端不再传 token/instanceid，服务端按业务员账号解析
    _acc_recipient = (sender_recipient or "").strip()
    if _acc_recipient:
        _acc = WHATSAPP_ACCOUNTS.get(_acc_recipient) or {}
        token = token or _acc.get("token") or _acc.get("ultramsg_token") or ""
        instanceid = instanceid or _acc.get("instance_id") or ""
    if not token or not instanceid:
        return JSONResponse(status_code=400,
                            content={"success": False, "message": "missing_account"})

    try:
        # 1. 保存上传的文件到临时位置
        #    大文件（几十 MB 的视频）写盘会卡住整个事件循环 → 放线程池执行
        safe_name = os.path.basename(file.filename or "file")
        temp_file_path = f"/tmp/{uuid.uuid4().hex}_{safe_name}"

        def _save_upload():
            with open(temp_file_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)

        await asyncio.to_thread(_save_upload)

        max_mb = _U.max_mb
        if os.path.getsize(temp_file_path) > max_mb * 1024 * 1024:
            try:
                os.remove(temp_file_path)
            except Exception:
                pass
            return JSONResponse(status_code=413,
                                content={"success": False, "message": "file_too_large"})
        
        # 2. 确定文件类型
        detected_type = None
        if auto_detect_type and not file_type:
            detected_type = get_file_type_by_extension(file.filename)
        elif file_type:
            detected_type = file_type
        else:
            detected_type = 'document'  # 默认为文档
        
        if _U.strict_mime:
            sniffed = _sniff_file_type(temp_file_path)
            if sniffed and sniffed != detected_type:
                try:
                    os.remove(temp_file_path)
                except Exception:
                    pass
                return JSONResponse(status_code=415,
                                    content={"success": False,
                                             "message": "mime_mismatch"})

        if detected_type not in ['document', 'image', 'video']:
            raise HTTPException(status_code=400, detail="文件类型必须是 document, image 或 video")
        
        # 3. 对于视频文件，优先使用URL方式
        response = None
        video_url = None
        
        if detected_type in ('video', 'document', 'image') and use_url_for_video:
            # 保存到 nginx 目录。对外 URL 只用 uuid + 白名单扩展名，
            # 避免中文/空格/?/#/& 破坏 URL；原文件名单独随消息发送。
            video_filename = safe_stored_media_name(file.filename)
            nginx_video_path = os.path.join(NGINX_VIDEO_DIR, video_filename)
            
            # 移动文件到nginx目录（跨盘移动会整份拷贝，放线程池）
            await asyncio.to_thread(shutil.move, temp_file_path, nginx_video_path)
            temp_file_path = None  # 已移动，不需要再删除临时文件
            
            # 生成可访问的URL（CRM 里用它播放）
            video_url = f"{BASE_URL}/{video_filename}"

            # 先把文件交给 UltraMsg 自己的存储，再发它给的链接。
            # 原因：某些实例（例如 sam）拉不到我们 8080 端口上的文件，
            # 会退化成「文档」发出去，客户点开就是「文档不存在」。
            _send_url = video_url
            try:
                from services.ifp_video_service import upload_media_to_ultramsg
                _hosted = await asyncio.to_thread(
                    upload_media_to_ultramsg, instanceid, token, video_url,
                    file.filename or "video.mp4")
                if _hosted:
                    _send_url = _hosted
                    print(f"[media-file] 视频已上传 UltraMsg: {_hosted[:70]}")
            except Exception as _ue:
                print(f"[media-file] 上传 UltraMsg 失败（改用直链）: {_ue}")

            # Phase 5：Outbox/权限/幂等由统一发送服务负责
            _sender = (sender_recipient or "").strip()
            if not _sender:
                _sender = next((r for r, a in WHATSAPP_ACCOUNTS.items()
                                if isinstance(a, dict)
                                and a.get("instance_id") == instanceid), "")
            response = await _send_media_via_service(
                to=to, recipient=_sender, instanceid=instanceid,
                file_type=detected_type, media_url=_send_url,
                filename=file.filename or "", caption=caption or "",
                action_id=(action_id or ""))
            
        else:
            # Base64 方式：同样经统一服务（人工作用路径）
            _sender = (sender_recipient or "").strip()
            if not _sender:
                _sender = next((r for r, a in WHATSAPP_ACCOUNTS.items()
                                if isinstance(a, dict)
                                and a.get("instance_id") == instanceid), "")
            with open(temp_file_path, "rb") as _f:
                _b64 = base64.b64encode(_f.read()).decode("utf-8")
            response = await _send_media_via_service(
                to=to, recipient=_sender, instanceid=instanceid,
                file_type=detected_type, media_url=_b64,
                filename=file.filename or "", caption=caption or "",
                action_id=(action_id or ""))
        
        # 4. 清理临时文件（先留一份到 nginx 目录，方便聊天里能点开预览）
        _local_copy_url = ""
        try:
            if temp_file_path and os.path.exists(temp_file_path):
                _stored = safe_stored_media_name(file.filename)
                shutil.copyfile(temp_file_path, os.path.join(NGINX_VIDEO_DIR, _stored))
                _local_copy_url = f"{BASE_URL}/{_stored}"
                print(f"[file-db] 已留本地副本: {_local_copy_url}")
        except Exception as _ce:
            print(f"[file-db] 留本地副本失败（忽略）: {_ce}")

        if temp_file_path and os.path.exists(temp_file_path):
            os.remove(temp_file_path)

        # 4.5 写数据库
        #   · 拿到媒体 url → 立刻自己插一条「带文件名」的记录（不等 UltraMsg 回显）
        #   · 拿不到 url → 交给后台任务重试（回显落库后补文件名）
        #   · 发送失败（非 200）→ 什么都不写，绝不能留一条假的「已发送」
        try:
            _resp_json = response.json()
            _media_url = (_resp_json.get("url")
                          or _resp_json.get("media_url")
                          or _resp_json.get("data", {}).get("url")
                          or "")
            _msg_id = str(_resp_json.get("id") or "")
            if (response.status_code != 200
                    or str(_resp_json.get("sent", "")).lower() == "false"
                    or not _msg_id):
                print(f"[file-db] 发送失败，不写记录: {to} | {file.filename} | "
                      f"HTTP {response.status_code} | id={_msg_id!r} | {str(_resp_json)[:300]}")
                return JSONResponse(
                    status_code=502,
                    content={
                        "success": False,
                        "message": "UltraMsg 未返回真实消息 ID，按发送失败处理",
                        "api_response": _resp_json,
                    },
                )
            # UltraMsg 发「文档」时经常不返回 url（只有图片/视频才有），
            # 这种情况用我们自己的 nginx 副本地址；副本也没做成时只留文件名
            # 记录用哪个链接：优先 UltraMsg 回显的地址，其次我们自己 nginx 的那份
            _record_url = _media_url or _local_copy_url or (video_url or "")
            _chat_value = _record_url or ("📎 " + (file.filename or "文件"))
            _sender_recipient = (sender_recipient or "").strip()
            if not _sender_recipient:
                _sender_recipient = next(
                    (r for r, a in WHATSAPP_ACCOUNTS.items()
                     if isinstance(a, dict) and a.get("token") == token), "")
            if not _sender_recipient:
                _sender_recipient = next(
                    (r for r, a in WHATSAPP_ACCOUNTS.items()
                     if isinstance(a, dict) and a.get("instance_id") == instanceid), "")
            if not _sender_recipient:
                _sender_recipient = _recipient_from_internal_token(
                    request.query_params.get("token", ""))
            print(f"[file-db] 归属 form={sender_recipient!r} "
                  f"instance={instanceid!r} -> {_sender_recipient!r}")
            await _insert_sent_file_row(
                to=to, media_url=_chat_value,
                filename=file.filename or "", msg_id=_msg_id,
                recipient=_sender_recipient)
            # 业务员从 CRM 上传文件 = 人工介入；否则客户回复时 AI 仍会插话
            if _sender_recipient:
                await mark_human_sent(to, _sender_recipient)
            print(f"[file-db] 已处理: {to} | {file.filename} | "
                  f"url={'UltraMsg' if _media_url else ('本地' if _local_copy_url else '仅文件名')}")
        except RuntimeError:
            pass
        except Exception as _e:
            print(f"[file-db] 记录失败（不影响发送）: {_e}")
        
        # 5. 返回结果
        result = response.json()
        
        if response.status_code == 200:
            return JSONResponse(
                status_code=200,
                content={
                    "success": True,
                    "message": "文件发送成功",
                    "api_response": result,
                    "file_info": {
                        "original_name": file.filename,
                        "detected_type": detected_type,
                        "used_url_method": (detected_type == 'video' and use_url_for_video),
                        "video_url": video_url if video_url else None,
                        "record_url": _record_url if '_record_url' in dir() else "",
                        # 发送方稳定身份：前端本地乐观气泡要用它，才能和推送的那条合并
                        "client_id": (result.get("client_id") or "")
                    }
                }
            )
        else:
            return JSONResponse(
                status_code=response.status_code,
                content={
                    "success": False,
                    "message": "文件发送失败",
                    "api_response": result
                }
            )
            
    except Exception as e:
        # 清理临时文件
        if 'temp_file_path' in locals() and temp_file_path and os.path.exists(temp_file_path):
            os.remove(temp_file_path)
        
        raise HTTPException(status_code=500, detail=str(e))

