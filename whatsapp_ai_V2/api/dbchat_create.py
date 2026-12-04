"""Phase 25 · /db/new_chat 主入库路由（从 dbchat 抽出）。"""
import re
from datetime import datetime
from typing import Optional

import aiomysql
from aiomysql import Error
from fastapi import APIRouter, Header

db_create_router = APIRouter(
    prefix="/db",
    tags=["测试用聊天相关接口"],
    responses={404: {"description": "Not found"}},
)


@db_create_router.post("/new_chat")
async def create_new_chat(userID: str, chat: str, role: str, table: str,
                          conversation_id: Optional[str] = None,
                          recipient: Optional[str] = None,
                          sender_name: Optional[str] = None,
                          filename: Optional[str] = None,
                          quoted_sender: Optional[str] = None,
                          quoted_text: Optional[str] = None,
                          msg_id: Optional[str] = None,
                          x_internal_token: Optional[str] = Header(None)):
    """插入指定用户的新聊天记录。"""
    from common_func.internal_token import check_crm_token
    check_crm_token(x_internal_token)
    from api import dbchat as _d

    if table not in _d._ALLOWED_CHAT_TABLES:
        print(f"[入库] 拒绝未授权 table={table!r}")
        return {"status": "failed", "message": "不支持的 table"}

    _corr = _d._corr_id(recipient or "", msg_id or "")
    _origin_for_message = _d.classify_origin(role)
    print(f"[入库] corr={_corr} user={userID} msg={str(msg_id or '')[:50]} "
          f"origin={_origin_for_message}")

    # 入站自动建档（客户消息）：确保 customers 有记录，CRM 可搜索/回复
    if (role or "").strip().lower() == "user" and recipient:
        try:
            from common_func.customer_intake import ensure_inbound_customer
            await ensure_inbound_customer(userID, recipient, sender_name or "")
        except Exception as _ce:
            print(f"[建档] 入站自动建档失败（忽略）: {type(_ce).__name__}: {_ce}")

    from repositories.messaging.message_write_repository import MessageWriteRepository
    _write_repo = MessageWriteRepository(_d.get_db_connection)

    sender_name = await _d._group_sender_name(userID, sender_name, msg_id, recipient or "")
    if userID and str(userID).endswith("@g.us") and sender_name and "@" in str(sender_name):
        try:
            from common_func.group_member import resolve_group_member
            sender_name = await resolve_group_member(sender_name, recipient or "")
        except Exception as _ge:
            print(f"[群成员] 解析失败（忽略）: {_ge}")
            sender_name = str(sender_name).split("@")[0]

    if not filename and chat and ("ultramsgmedia" in str(chat) or str(chat).startswith("http")):
        try:
            _url = str(chat).split("\n")[0]
            for _p in ("ai: ", "user: ", "assistant: "):
                if _url.startswith(_p):
                    _url = _url[len(_p):]
            _url = _url.strip()
            if _url.startswith("http"):
                _hit_filename = await _write_repo.find_archive_filename(_url[:80])
                if _hit_filename:
                    filename = _hit_filename
                    print(f"[文件名] 从存档补上: {filename[:60]}")
        except Exception as _fe:
            print(f"[文件名] 补全失败（忽略）: {_fe}")

    if chat:
        try:
            _c0 = str(chat).split("\n")[0]
            for _p in ("ai: ", "user: ", "assistant: "):
                if _c0.startswith(_p):
                    _c0 = _c0[len(_p):]
            _c0 = _c0.strip()
            _EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic",
                    ".mp4", ".mov", ".webm", ".pdf", ".ogg", ".mp3", ".m4a")
            _has_ext = any(_c0.lower().endswith(e) for e in _EXT)
            _is_echo = ("ultramsgmedia" in _c0) and not _has_ext and not filename
            if _is_echo:
                if await _write_repo.has_recent_media_echo(userID):
                    print(f"[去重] {userID} 回显媒体重复，跳过入库")
                    return {"status": "success", "message": "duplicate media echo skipped"}
            elif _has_ext or filename:
                _d1, _d2 = await _write_repo.cleanup_media_echo(userID)
                if _d1 or _d2:
                    print(f"[去重] {userID} 清理回显: archive {_d1} / conversations {_d2}")
        except Exception as _de:
            print(f"[去重] 判断失败（按正常入库）: {_de}")

    if quoted_text and str(quoted_text).startswith(("true_", "false_")):
        try:
            _ref_time = datetime.now(_d.BUSINESS_TIMEZONE).replace(tzinfo=None)
            async with _d.get_db_connection() as _cr:
                async with _cr.cursor(aiomysql.DictCursor) as _curr:
                    _resolved = await _d.resolve_quoted_text(
                        _curr, str(quoted_text), userID,
                        _d.canonical_recipient(recipient or ""), _ref_time)
            if _resolved:
                quoted_text = _resolved
                print(f"[引用] 按 id 解析: {quoted_text[:60]}")
            else:
                quoted_text = ""
        except Exception as _re:
            print(f"[引用] 按 id 解析失败（忽略）: {_re}")
            quoted_text = ""

    if table == "conversations" and not quoted_text and chat:
        try:
            _body = str(chat).split("\n")[0].strip()
            for _p in ("ai: ", "user: ", "assistant: "):
                if _body.startswith(_p):
                    _body = _body[len(_p):]
            _body = _body.strip()
            _hit = await _write_repo.find_archive_quote(userID, msg_id, _body[:80])
            if _hit:
                quoted_sender = _hit.get("quoted_sender") or quoted_sender
                quoted_text = _hit.get("quoted_text") or quoted_text
                print(f"[引用] 从存档补上: {str(quoted_text)[:40]}")
        except Exception as _qe:
            print(f"[引用] 补全失败（忽略）: {_qe}")

    try:
        if not chat:
            return {"status": "failed", "message": "不能传入空值"}
        if table == "conversations":
            recipient = _d.canonical_recipient(recipient or "")
            if not recipient:
                return {"status": "failed", "message": "写入 conversations 必须提供 recipient"}

        record_id = await _write_repo.insert_chat(
            table=table, phone_number=userID, chat=chat, role=role,
            recipient=recipient, origin=_origin_for_message,
            sender_name=sender_name, filename=filename,
            quoted_sender=quoted_sender, quoted_text=quoted_text,
            msg_id=msg_id, conversation_id=conversation_id)

        if role in ("user", "customer") and chat and not re.match(r"^https?://", chat.strip()):
            try:
                from common_func.contact_extract import extract_contact_info
                found = extract_contact_info(chat)
                if found:
                    merged = await _write_repo.merge_extracted_profile(userID, found)
                    print(f"[客户资料] 自动提取 {userID}: {merged or ''}")
            except Exception as _ee:
                print(f"[客户资料] 自动提取失败（忽略）: {_ee}")

        return {
            "status": "success",
            "message": chat,
            "record_id": record_id,
            "correlation_id": _corr,
        }
    except Error as e:
        return {"status": "error", "message": f"插入错误: {str(e)}"}
