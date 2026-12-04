from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from typing import Optional
from common_func.client_data import get_db_connection, get_recipient_by_phone, insert_email_record, get_sales_by_conversation, insert_sales_record, update_pushname_by_phone, save_to_mysql_async, sync_to_customers, pull_chat_history, check_pushname_exists, insert_manage_clue, outbound_sender_name, canonical_recipient, resolve_quoted_text
from common_func.client_schema import _archive_instance_enabled
from common_func.message_origin import (
    classify as classify_origin, OUTBOUND_UNRESOLVED, HUMAN, CUSTOMER, AI, SYSTEM,
)
from common_func.ai_switch_emoji import classify as classify_handshake
from common_func.redis_client import get_redis
from common_func.pmodels import ClueInsertRequest
from common_func.message_utils import (
    corr_id as _corr_id_impl,
    group_sender_from_msgid as _group_sender_from_msgid_impl,
    group_sender_name as _group_sender_name_impl,
    offline_batch_key as _offline_batch_key_impl,
    map_provider_ack as _map_provider_ack_impl,
)
import aiomysql
from aiomysql import Error
import smtplib
from email.mime.text import MIMEText  # 纯文本邮件
from email.mime.multipart import MIMEMultipart  # 带附件/多类型内容的邮件
from email.header import Header  # 处理邮件头（标题、发件人、收件人）
from datetime import datetime, timedelta, timezone
import aiohttp
import json
import httpx
import phonenumbers
from phonenumbers import geocoder
import asyncio
import re
import os

# Phase 21：6003 地址可由环境变量覆盖，测试环境（6101）指向测试 6103，
# 默认值保持生产历史行为不变。
FOLLOWER_BASE_URL = (os.getenv("FOLLOWER_BASE_URL")
                     or "http://127.0.0.1:6003").rstrip("/")
import uuid
from dotenv import load_dotenv

load_dotenv()

db_router = APIRouter(
    prefix="/db",  # 接口前缀，最终接口路径会是 /db/chat_history、/db/new_chat
    tags=["测试用聊天相关接口"],  # 接口文档分类标签
    responses={404: {"description": "Not found"}},  # 通用响应配置
)

# Phase25 CP5a：路由实现拆到 dbchat_stats，保留旧导入路径兼容。
from api.dbchat_stats import customer_msg_count  # noqa: E402,F401
from api.dbchat_offline import _offline_batch_key  # noqa: E402,F401


async def _resolve_ai_state_phone(cur, phone: str, msg_id: str = "") -> str:
    """@lid 客户没有真实 @c.us 时，AI 状态写不进去；先从历史消息反查真实号码。"""
    raw = (phone or "").strip()
    if not raw.lower().endswith("@lid"):
        return raw
    lid = raw.split("@", 1)[0]
    try:
        if msg_id:
            await cur.execute(
                "SELECT phone_number FROM chat_history_archive "
                "WHERE msgid=%s AND phone_number LIKE '%%@c.us' LIMIT 1", (msg_id,))
            row = await cur.fetchone()
            if row:
                return row["phone_number"] if isinstance(row, dict) else row[0]
        await cur.execute(
            "SELECT phone_number FROM chat_history_archive "
            "WHERE msgid LIKE %s AND phone_number LIKE '%%@c.us' "
            "ORDER BY message_time DESC LIMIT 1", (f"%{lid}@lid%",))
        row = await cur.fetchone()
        if row:
            real = row["phone_number"] if isinstance(row, dict) else row[0]
            if real:
                return real
        await cur.execute(
            "SELECT 1 FROM customers WHERE BINARY phone_number=BINARY %s LIMIT 1", (raw,))
        if await cur.fetchone():
            return raw
    except Exception as e:
        print(f"[暗号] LID 解析失败（忽略）: {type(e).__name__}: {e}")
    return ""


async def _handle_handshake_state(phone: str, recipient: str, chat: str,
                                  origin: str = "", msg_id: str = "") -> None:
    """
    业务员发 🤝 暂停 AI，发 🤝🤝 恢复 AI。

    放在 6001 的存消息入口统一处理：
      · 不管走哪个 n8n 工作流（主链路 / IFP）都会生效
      · 平台直发、手机 WhatsApp 直发，只要消息落了库就能触发
    以前只有部分主工作流有这个节点，Sam/IFP 没有，所以 🤝 不暂停。

    ⚠️ 只有我方发出的消息才允许改 AI 开关（实施计划 §2.4：
    "必须来自明确的业务员操作"）。客户发 🤝 不能停掉自己的 AI；
    AI 自己发出的内容也不能反过来改开关。
    `outbound_unresolved` 仍然放行——否则在发送来源登记（阶段七）就绪前，
    业务员在手机上发 🤝 会失效。
    """
    if origin in (CUSTOMER, AI, SYSTEM):
        print(f"[暗号] 忽略非业务员消息里的表情开关: {phone}/{recipient} origin={origin}")
        return
    action = classify_handshake(chat)
    if action is None:
        return
    enabled = 0 if action == "pause" else 1
    try:
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                state_phone = await _resolve_ai_state_phone(cur, phone, msg_id)
                if not state_phone:
                    print(f"[暗号] {phone} 无法解析真实号码，跳过 AI 状态写入")
                    return
                await cur.execute(
                    "INSERT IGNORE INTO customer_contacts (phone_number, recipient) "
                    "VALUES (%s,%s)", (state_phone, recipient))
            await conn.commit()
        from common_func.client_data import set_ai_state
        ok = await set_ai_state(phone=state_phone, enabled=enabled, recipient=recipient)
        if ok and enabled == 1:
            # 恢复 AI 必须同时解除人工接管，否则界面显示已接入、AI 仍被闸门拦住
            try:
                from common_func.takeover import clear_takeover
                await clear_takeover(state_phone, recipient)
            except Exception as _te:
                print(f"[暗号] 解除人工接管失败（忽略）: {type(_te).__name__}: {_te}")
        print(f"[暗号] {phone} -> {state_phone}/{recipient} "
              f"{'暂停' if enabled == 0 else '恢复'} AI -> {ok}")
    except Exception as e:
        print(f"[暗号] 处理失败（忽略）: {type(e).__name__}: {e}")


async def _ensure_shared_contact_state(phone: str, recipient: str) -> None:
    """
    客户同时联系第二个业务员时，为该业务员补独立状态。

    必须在这里做：n8n 先存客户消息，再查 new_client.ai_state。
    如果只补 customer_contacts 不补 state，n8n 会读到原主归属的 ai_state=0，
    直接把 AI 拦掉，6003 根本没机会判断。
    """
    if not phone or not recipient:
        return
    try:
        from repositories.customer_state_repository import ensure_shared_contact_state
        await ensure_shared_contact_state(phone, recipient)
    except Exception as e:
        print(f"[共享客户] 补状态失败 {phone}/{recipient}: {e}")


def _corr_id(instance: str, msgid: str) -> str:
    """兼容包装：实现已迁至 common_func/message_utils.py。"""
    return _corr_id_impl(instance, msgid)


def _group_sender_from_msgid(msg_id: str) -> str:
    """兼容包装：实现已迁至 common_func/message_utils.py。"""
    return _group_sender_from_msgid_impl(msg_id)


async def _group_sender_name(user_id: str, sender_name: Optional[str],
                            msg_id: Optional[str], recipient: str) -> Optional[str]:
    """兼容包装：实现已迁至 common_func/message_utils.py。"""
    return await _group_sender_name_impl(user_id, sender_name, msg_id, recipient)


# 消息过期时间：4天
EXPIRE_DAYS = 4
BUSINESS_TIMEZONE = timezone(timedelta(hours=8))

# Phase 13 · P0-08 修复：/db/chat_history 与 /db/new_chat 的 table 参数会拼进 SQL，
# 只允许业务实际使用的白名单表，杜绝任意表名/注入。
_ALLOWED_CHAT_TABLES = {"conversations", "sales"}

async def delete_client_by_phone(phone_number: Optional[str] = None, conversation_id: Optional[str] = None):
    from api.dbchat_manage import delete_client_by_phone as _impl
    return await _impl(phone_number, conversation_id)


async def get_new_chat(userID: str, role: str, recipient: str):
    from api.dbchat_manage import get_new_chat as _impl
    return await _impl(userID, role, recipient)
            


@db_router.get("/chat_history")
async def get_dbchat_history(userID: str, table: str, list_data: Optional[bool] = False, limit: Optional[int] = 30, time: bool = False, recipient: Optional[str] = None):
    """获取指定用户的最近对话历史
    
    Args:
        userID: 用户ID（手机号）
        table: 数据表名
        recipient: 业务账号；读取 conversations 时必填，避免跨账号共享上下文
        list_data: 是否返回列表格式，默认False返回字符串
        limit: 返回的对话条数，默认30条
        time: 是否显示时间，默认False不显示时间，True时显示时间
    """
    try:
        if table not in _ALLOWED_CHAT_TABLES:
            print(f"[历史] 拒绝未授权 table={table!r}")
            return {"status": "failed", "message": "不支持的 table"}
        # Phase 15.6：limit 只允许 1..1000（默认仍为 30），与 /db/search_chat 对齐。
        try:
            limit = int(limit)
        except Exception:
            limit = 30
        limit = max(1, min(limit, 1000))
        if table == "conversations":
            recipient = canonical_recipient(recipient or "")
            if not recipient:
                return {"status": "failed", "message": "读取 conversations 必须提供 recipient"}
        elif not (recipient or "").strip():
            return {"status": "failed", "message": "读取 sales 必须提供 recipient"}

        # Phase 13：SQL 已迁移到 repositories/messaging/message_history_repository.py
        from repositories.messaging.message_history_repository import MessageHistoryRepository
        rows = await MessageHistoryRepository(get_db_connection).get_recent_history(
            table, userID, recipient, limit)

        # 读取时去掉 UltraMsg 的「回显媒体」：
        # 我方发图片会入库两条（nginx 带后缀 + S3 无后缀），界面上就成了「图片 + 文件」。
        # 这里成对判断：无后缀的那条如果 20 秒内存在带后缀/带文件名的媒体，就丢弃。
        try:
            _EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic",
                    ".mp4", ".mov", ".webm", ".pdf", ".ogg", ".mp3", ".m4a")
            _kept = []
            for _r in rows:
                _u = str(_r.get("chat") or "").split("\n")[0].lower()
                _fn = str(_r.get("filename") or "").strip()
                if "ultramsgmedia" not in _u or any(_u.endswith(e) for e in _EXT) or _fn:
                    _kept.append(_r)
                    continue
                _rt = _r.get("time")
                _dup = False
                for _o in rows:
                    if _o is _r:
                        continue
                    _ou = str(_o.get("chat") or "").split("\n")[0].lower()
                    _ofn = str(_o.get("filename") or "").strip()
                    if not (_ofn or any(_ou.endswith(e) for e in _EXT)):
                        continue
                    _ot = _o.get("time")
                    try:
                        if _rt and _ot and abs((_rt - _ot).total_seconds()) <= 20:
                            _dup = True
                            break
                    except Exception:
                        continue
                if not _dup:
                    _kept.append(_r)
            rows = _kept
        except Exception as _de:
            print(f"[去重] 读取过滤失败（忽略）: {_de}")

        # 读取时还原引用：历史数据里 quoted_text 可能只是一条 msgid，
        # 或者被旧版 quote_fix 写成了 "[文件]（链接）" 这种没有 URL 的占位符。
        # 这里统一走 resolve_quoted_text，能还原成 "[图片] http://..."。
        try:
            _need = []
            for _r in rows:
                _q = str(_r.get("quoted_text") or "").strip()
                if (_q.startswith(("true_", "false_"))
                        or _q in ("[文件]（链接）", "[文件]", "[图片]", "[视频]", "[语音]")):
                    _need.append(_r)
            if _need:
                async with get_db_connection() as _cr3:
                    async with _cr3.cursor(aiomysql.DictCursor) as _cur3:
                        for _r in _need:
                            _q = str(_r.get("quoted_text") or "").strip()
                            _resolved = await resolve_quoted_text(
                                _cur3, _q, userID, recipient or "", _r.get("time"))
                            # 解析不出来就清空，绝不把 id / 占位符丢给前端
                            _r["quoted_text"] = _resolved or ""
        except Exception as _qe2:
            print(f"[引用] 读取时还原失败（忽略）: {_qe2}")
        
        # 情况1：同时需要列表格式和时间（用于微信聊天界面风格）
        if list_data and time:
            chat_list = []
            for item in rows:
                if item.get("chat"):
                    chat_time = item.get("time")
                    time_str = ""
                    if chat_time:
                        if hasattr(chat_time, 'strftime'):
                            time_str = chat_time.strftime("%Y-%m-%d %H:%M:%S")
                        else:
                            time_str = str(chat_time)
                    
                    chat_list.append({
                        "time": time_str,
                        "chat": item.get("chat", ""),
                        "role": item.get("role", ""),
                        "sender_name": item.get("sender_name") or "",
                        "filename": item.get("filename") or "",
                        "quoted_sender": item.get("quoted_sender") or "",
                        "quoted_text": item.get("quoted_text") or ""
                    })
            return {
                "status": "success",
                "user": userID,
                "list_data": chat_list
            }
        
        # 情况2：只需要时间，但不需要列表格式（返回带时间戳的字符串）
        elif time:
            chat_list = []
            for item in rows:
                if item.get("chat"):
                    chat_time = item.get("time")
                    if chat_time:
                        if hasattr(chat_time, 'strftime'):
                            time_str = chat_time.strftime("%Y-%m-%d %H:%M:%S")
                        else:
                            time_str = str(chat_time)
                        chat_list.append(f"【{time_str}】 {item.get('chat', '')}")
                    else:
                        chat_list.append(item.get('chat', ''))
            chat_history = '\n'.join(chat_list)
            return {
                "status": "success",
                "user": userID,
                "data": chat_history,
            }
        
        # 情况3：只需要列表格式，不需要时间（原有逻辑）
        elif list_data:
            chat_list = [{"chat": item.get("chat", ""), "role": item.get("role", ""),
                          "sender_name": item.get("sender_name") or "",
                          "filename": item.get("filename") or "",
                          "quoted_sender": item.get("quoted_sender") or "",
                          "quoted_text": item.get("quoted_text") or ""} for item in rows if item.get("chat")]
            return {
                "status": "success",
                "user": userID,
                "list_data": chat_list
            }
        
        # 情况4：都不需要（返回纯文本字符串）
        else:
            chat_list = [item.get("chat", "") for item in rows if item.get("chat")]
            chat_history = '\n'.join(chat_list)
            return {
                "status": "success",
                "user": userID,
                "data": chat_history,
            }
        
    except Error as e:
        return {"status": "error", "message": f"查询错误: {str(e)}"}

async def _maybe_mark_takeover(origin: str, phone: str, recipient: str) -> bool:
    """来源被明确声明为人工时，写入持久化接管标记。

    只在 origin == human 时生效：
      * 未登记 / 来源未定（outbound_unresolved）→ 不写，避免把 AI 回复误判成人工。
      * 失败只记录日志，不影响消息入库。
    """
    if origin != HUMAN or not phone or not recipient:
        return False
    try:
        from common_func.takeover import (
            REASON_HUMAN_MESSAGE, set_takeover as _set_takeover)
        _by = outbound_sender_name(recipient) or recipient
        ok = await _set_takeover(
            phone, recipient, by=_by, reason=REASON_HUMAN_MESSAGE)
        if ok:
            # 人工接管必须同时暂停 AI，避免「接管中 + AI 开」并存
            try:
                from common_func.client_data import set_ai_state as _set_ai
                await _set_ai(phone=phone, enabled=0, recipient=recipient)
                print(f"[接管] {phone}/{recipient} 已标记人工接管并暂停 AI")
            except Exception as _ae:
                print(f"[接管] 暂停 AI 失败（忽略）: {type(_ae).__name__}: {_ae}")
        return ok
    except Exception as _te:
        print(f"[接管] 写入失败（不影响入库）: {type(_te).__name__}: {_te}")
        return False


# 发送方 → 存入 Redis 消息列表（带时间戳） → 检查接收方在线 → 在线推送 / 离线存入离线消息队列
@db_router.post("/redis_chat")
async def create_redis_chat(userID: str, chat: str, role: str, conversation_id: str, recipient: str, msg_id: str,
                             sender_name: Optional[str] = None, filename: Optional[str] = None,
                             quoted_sender: Optional[str] = None, quoted_text: Optional[str] = None,
                             from_me: bool = False, event_type: str = "", origin: str = "",
                             author: str = "", instance: str = ""):
    """插入新聊天消息到Redis，根据接收方在线状态决定是否WebSocket推送，离线则进入离线队列"""

    _corr = _corr_id(recipient or "", msg_id or "")
    print(f"[入库] corr={_corr} redis user={userID} msg={str(msg_id or '')[:50]}")

    try:
        if not chat:
            return {
                "status": "failed",
                "message": "不能传入空值"
            }
        recipient = canonical_recipient(recipient)
        if not recipient:
            return {"status": "failed", "message": "recipient 不能为空"}

        # ===== 来源分类（阶段三，只记录不判断）=====
        # 必须在 role 被改写成业务员显示名之前算，否则 user/ai 信息已丢失。
        # 结果只写入 origin 列；不改 role 语义、不参与任何 AI 放行判断。
        _origin = classify_origin(
            role, from_me=from_me, event_type=event_type, declared=origin,
            author=author)

        # 己方消息：发送方若登记过 provider 消息号对应的来源，以登记为准。
        # 查不到就保持 outbound_unresolved——不靠文本/时间窗口猜人工还是 AI。
        if _origin == OUTBOUND_UNRESOLVED and msg_id:
            try:
                from common_func.outbound_origin import resolve as _resolve_origin
                _known_origin = await _resolve_origin(msg_id)
                if _known_origin:
                    _origin = _known_origin
            except Exception as _oe:
                print(f"[来源] 反查失败（保持未定）: {type(_oe).__name__}: {_oe}")

        # ===== 阶段四：业务员主动发起 → 持久化人工接管 =====
        # 只在来源被**明确声明**为 human 时写入，绝不由"未登记/猜"推断。
        # 这样在发送方登记能力（阶段七）就绪前，本分支是休眠的，不会误伤 AI。
        await _maybe_mark_takeover(_origin, userID, recipient)

        # The webhook's role can be hard-coded incorrectly in an n8n workflow.
        # The assigned WhatsApp account owner is authoritative for outbound messages.
        if (role or "").strip().lower() == "user":
            role = "user"
        else:
            role = outbound_sender_name(recipient) or role
        if recipient:
            conversation_id = f"{userID}+{recipient}"

        # 入站自动建档：客户发来的消息（role=user 且非我方发送）确保 customers 有记录
        if (role or "").strip().lower() == "user" and not from_me:
            try:
                from common_func.customer_intake import ensure_inbound_customer
                await ensure_inbound_customer(userID, recipient, sender_name or "")
            except Exception as _ce:
                print(f"[建档] 入站自动建档失败（忽略）: {type(_ce).__name__}: {_ce}")

        # 群聊：n8n 没传 author 时，用 msgid 末尾的 @lid 反查名字，
        # 否则 CRM 只显示一个默认头像，分不清是谁在说话。
        sender_name = await _group_sender_name(userID, sender_name, msg_id, recipient)

        # 共享客户：第二个业务员第一次收到该客户消息时，补独立 AI 状态，
        # 否则 n8n 的 new_client.ai_state 仍是原主归属的 0，AI 会被直接拦掉。
        if (role or "").strip().lower() == "user":
            await _ensure_shared_contact_state(userID, recipient)

        # 暗号统一在这里处理：主链路 / IFP / 平台直发 / 手机直发都生效
        await _handle_handshake_state(userID, recipient, chat, _origin, msg_id=msg_id)

        # 生成消息唯一ID
        
        now = datetime.now(BUSINESS_TIMEZONE).replace(tzinfo=None)

        # 准备存储的消息数据
        message_data = {
            "msg_id": msg_id,
            "phone_number": userID,
            "chat": chat,
            "role": role,
            "time": now.isoformat(),
            "conversation_id": conversation_id,
            "recipient": recipient,
            "sender_name": sender_name,
            "filename": filename,
            "quoted_sender": quoted_sender,
            "quoted_text": quoted_text,
            "origin": _origin,
            # Phase 17.5：新 n8n 传 instance 后写入 archive；旧调用为空保持兼容
            "instance": instance,
        }

        # 写入 MySQL：以前是 asyncio.create_task 火忘式写入，任务抛异常没人知道，
        # HTTP 照样回 200，n8n 以为存好了 → 刷新后消息消失（本地缓存又被清掉）。
        # 现在等它写完并重试，失败就明确返回 failed，让调用方知道要重发。
        stored = False
        duplicate = False
        for _attempt in range(3):
            try:
                _result = await save_to_mysql_async(message_data)
            except Exception as _se:
                print(f"[入库] 第 {_attempt + 1} 次写入异常: {type(_se).__name__}: {_se}")
                _result = False
            if _result == "duplicate":
                duplicate = True
                stored = True
                break
            stored = bool(_result)
            if stored:
                break
            await asyncio.sleep(0.4 * (_attempt + 1))

        if not stored:
            print(f"[入库] 消息保存失败，拒绝推送: {userID} / {str(chat)[:60]}")
            # 用 503 让 n8n 这次执行明确失败（配合节点重试），而不是假装成功
            return JSONResponse(status_code=503, content={
                "status": "failed",
                "message": "消息入库失败，请重试",
                "record_id": msg_id,
            })

        # 真正写入成功后才确认 claim；失败时 claim 保持 confirmed=0，
        # TTL 到期后允许重试。
        if msg_id:
            await _confirm_msg_seen(msg_id)

        if duplicate:
            # 同一条消息的重复回调 / UltraMsg 的媒体回显（S3 无后缀）已经不再入库，
            # 也绝不能推给前端，否则会多出一个「文件 / 点击查看」气泡。
            print(f"[入库] 重复消息，跳过推送: {userID} / {str(chat)[:50]}")
            return {
                "status": "success",
                "message": "duplicate skipped",
                "record_id": msg_id,
                "pushed": False,
                "offline_queued": False,
            }

        # 引用在 save_to_mysql_async 里已经被还原成 "[图片] http://..."，
        # 这里同步给 WebSocket，前端实时显示时也能看到引用条。
        quoted_text = message_data.get('quoted_text') or quoted_text
        quoted_sender = message_data.get('quoted_sender') or quoted_sender




        # ========== 处理消息推送/离线存储 ==========
        pushed = False
        offline_queued = False

        if recipient:
            # 提取离线消息存储为独立函数
            async def save_to_offline_queue():
                offline_queue_key = f"offline_queue:{recipient}"
                offline_msg = {
                    "msg_id": msg_id,
                    "client_id": (message_data.get("client_id") or ""),
                    "phone_number": userID,
                    "chat": chat,
                    "role": role,
                    "time": now.isoformat(),
                    "conversation_id": conversation_id,
                    "recipient": recipient,
                    "sender_name": sender_name,
                    "filename": filename,
                    "quoted_sender": quoted_sender,
                    "quoted_text": quoted_text
                }
                r = await get_redis()
                await r.rpush(offline_queue_key, json.dumps(offline_msg))
                await r.expire(offline_queue_key, EXPIRE_DAYS * 24 * 3600)

            # 尝试实时推送
            # 以前是「先查 is_online，在线才推」，只要那次查询失败/超时/
            # 页面刚重连还没登记，消息就只进离线队列 —— 前端必须手动点拉取才看得到。
            # 现在改成**无条件推送**：6003 那边没有连接会直接忽略，代价只是一次本地 HTTP；
            # 推失败（6003 没起来/超时）才落离线队列。
            try:
                async with aiohttp.ClientSession() as session:
                    notify_data = {
                        "phone": userID,
                        "msg_id": msg_id,
                        # 发送方稳定身份（回显合并时从发送记录带出来）；
                        # 前端用它把「即时推送 / 回显 / 历史拉取」精确合并
                        "client_id": (message_data.get("client_id") or ""),
                        "chat": chat,
                        "role": role,
                        "recipient": recipient,
                        "filename": filename or "",
                        "sender_name": sender_name or "",
                        "quoted_sender": quoted_sender or "",
                        "quoted_text": quoted_text or "",
                        "time": now.isoformat()
                    }
                    try:
                        async with session.post(
                            f"{FOLLOWER_BASE_URL}/follower/notify_new_msg",
                            json=notify_data,
                            timeout=aiohttp.ClientTimeout(total=3)
                        ) as resp:
                            if resp.status == 200:
                                pushed = True
                            else:
                                print(f"WebSocket通知失败: {resp.status}")
                    except Exception as e:
                        print(f"WebSocket推送异常: {e}")

            except Exception as e:
                print(f"WebSocket通知异常: {str(e)}")

            # 未推送成功 → 放入离线队列
            if not pushed:
                try:
                    await save_to_offline_queue()
                    offline_queued = True
                except Exception as e:
                    print(f"离线队列存储失败: {e}")
                    # 这里需要记录失败日志，可能需要后续补偿机制

        return {
            "status": "success",
            "message": chat,
            "record_id": msg_id,
            "pushed": pushed,
            "offline_queued": offline_queued,
            "correlation_id": _corr,
        }

    except Exception as e:
        return {"status": "error", "message": f"插入错误: {str(e)}"}




# ========== 离线消息：领取 + ACK（实现已拆到 api.dbchat_offline） ==========
async def get_offline_messages(recipient: str, consumer: str = "", lease_seconds: int = 60):
    from api import dbchat_offline as _off
    _off.get_redis = get_redis  # 兼容旧测试/替换点
    return await _off.get_offline_messages(recipient, consumer, lease_seconds)


async def ack_offline_messages(request: Request):
    from api import dbchat_offline as _off
    _off.get_redis = get_redis
    return await _off.ack_offline_messages(request)

#获取指定conversation_id的聊天内容

async def get_chat_meta(conversation_id: str):
    """
    只返回「后补的元数据」：文件名 + 引用内容，给 CRM 静默刷新本地缓存用。

    为什么需要：CRM 把聊天记录缓存到浏览器（IndexedDB），而文件名、引用这些
    信息往往是消息落库之后才补上的（UltraMsg 回调不带文件名、引用要单独写），
    缓存里的旧记录就一直缺这些字段。这个接口体量很小，可以随打开会话时调用。
    """
    try:
        if not conversation_id:
            return {"status": "failed", "message": "conversation_id 不能为空"}
        # Phase 13：SQL 已迁移到 repositories/messaging/message_archive_repository.py
        from repositories.messaging.message_archive_repository import MessageArchiveRepository
        rows = await MessageArchiveRepository().get_chat_meta_rows(conversation_id)
        return {"status": "success", "data": [
            {
                "id": str(r["id"]),
                # 缓存里的 id 不一定等于数据库 id，前端还要靠 msgid / 时间+正文 匹配
                "msg_id": r.get("msgid") or "",
                "time_sec": int(
                    r["message_time"].replace(tzinfo=BUSINESS_TIMEZONE).timestamp()
                ) if r.get("message_time") else 0,
                "chat_preview": (r.get("chat") or "")[:40],
                "filename": r.get("filename") or "",
                "quoted_sender": r.get("quoted_sender") or "",
                "quoted_text": r.get("quoted_text") or "",
            } for r in rows
        ]}
    except Exception as e:
        return {"status": "error", "message": str(e)}


async def get_all_history(conversation_id: str):
    """获取指定会话的所有聊天记录。

    Phase 35：这里曾经和 `api/dbchat_history.py` 各有一份完全相同的映射，
    线上路由用的是后者 —— 只改这份不会生效（本次 bug 的排查陷阱）。
    现在只保留一份实现，此函数转发，避免两份实现再次跑偏。
    """
    from api.dbchat_history import get_all_history as _impl
    return await _impl(conversation_id)


async def search_chat(userID: str, recipient: str, q: str = "", limit: int = 200, days: int = 0):
    """
    按关键词搜索某个客户的聊天记录（读 chat_history_archive，含 AI 暂停期间的全量记录）

    :param userID: 客户手机号（带 @c.us）
    :param recipient: 业务账号，搜索范围限定在该账号的会话
    :param q: 关键词（不区分大小写；%，_ 会被转义成普通字符）
    :param limit: 最多返回多少条（默认 200，上限 1000）
    :param days: 只搜最近 N 天；0 = 全部
    """
    try:
        if not userID:
            return {"status": "failed", "message": "userID 不能为空"}
        recipient = canonical_recipient(recipient)
        if not recipient:
            return {"status": "failed", "message": "recipient 不能为空"}
        keyword = (q or "").strip()
        if not keyword:
            return {"status": "failed", "message": "关键词不能为空"}

        try:
            limit = int(limit)
        except Exception:
            limit = 200
        limit = max(1, min(limit, 1000))

        try:
            days = int(days)
        except Exception:
            days = 0
        # LIKE 通配符转义在 Repository 内完成；展示格式保持不变
        from repositories.messaging.message_history_repository import MessageHistoryRepository
        total, rows = await MessageHistoryRepository().search_archive(
            userID, recipient, keyword, limit, days)

        out = []
        for row in rows:
            role = (row.get("role") or "")
            if role == "user":
                label = "客户"
            elif role == "ai":
                label = "AI"
            else:
                label = role or "业务员"
            out.append({
                "id": row.get("id"),
                "role": role,
                "role_label": label,
                "chat": row.get("chat") or "",
                "time": row["message_time"].isoformat() if row.get("message_time") else None,
                "sender_name": row.get("sender_name") or "",
                "filename": row.get("filename") or "",
            })

        return {
            "status": "success",
            "userID": userID,
            "keyword": keyword,
            "total": total,
            "returned": len(out),
            "messages": out,
        }
    except Exception as e:
        return {"status": "error", "message": f"搜索失败: {str(e)}"}




#只给Mike使用就行，也不用websocket了， 只保留conversations部分
MSG_SEEN_DDL = """
CREATE TABLE IF NOT EXISTS msg_seen (
  msgid VARCHAR(191) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  confirmed TINYINT NOT NULL DEFAULT 0,
  instance VARCHAR(32) NOT NULL DEFAULT '',
  state VARCHAR(16) NOT NULL DEFAULT 'received',
  attempts INT NOT NULL DEFAULT 0,
  claim_version BIGINT NOT NULL DEFAULT 0,
  lease_until DATETIME(3) NULL,
  last_error VARCHAR(2000) NULL,
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (msgid),
  KEY idx_time (created_at),
  KEY idx_msg_seen_state (state, lease_until)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""

# 认领租约：worker 处理超时后可被安全接管（靠 fencing token 防止旧 Worker 提交）
CLAIM_LEASE_SECONDS = int(os.getenv("CLAIM_MSG_LEASE_SECONDS", "120"))
CLAIM_MAX_ATTEMPTS = int(os.getenv("CLAIM_MSG_MAX_ATTEMPTS", "5"))


async def _confirm_msg_seen(msgid: str, instance: Optional[str] = None):
    """Mark a claim confirmed only after the chat row was actually stored."""
    if not msgid:
        return
    try:
        async with get_db_connection() as connection:
            async with connection.cursor() as cursor:
                if instance is not None:
                    await cursor.execute(
                        "UPDATE msg_seen SET confirmed=1, state='processed', lease_until=NULL, "
                        "updated_at=NOW(3) WHERE msgid=%s",
                        (f"{instance}:{msgid}",))
                else:
                    # 兼容旧调用点：不知道 instance 时按后缀匹配
                    await cursor.execute(
                        "UPDATE msg_seen SET confirmed=1, state='processed', lease_until=NULL, "
                        "updated_at=NOW(3) "
                        "WHERE msgid=%s OR SUBSTRING_INDEX(msgid, ':', -1)=%s",
                        (msgid, msgid))
            await connection.commit()
    except Exception as e:
        print(f"[幂等] confirmed 更新失败（忽略）: {e}")


async def _verify_claim_committed(key: str, expected_token: Optional[int],
                                  expected_lease) -> Optional[int]:
    """commit 报错但可能已落库：用 claim_token + lease 复核（Phase 16 · P1）。

    只有能证明"这次认领确实写进去了"才返回 token；否则返回 None 交给调用方
    fail-closed。另开一条连接查询，避免使用可能处于异常状态的原连接。
    """
    if not expected_token:
        return None
    try:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT claim_version, state, confirmed, lease_until "
                    "FROM msg_seen WHERE msgid=%s", (key,))
                row = await cursor.fetchone() or {}
        if row.get("state") != "processing" or row.get("confirmed"):
            return None
        token = int(row.get("claim_version") or 0)
        if token != int(expected_token):
            return None
        lease = row.get("lease_until")
        if lease and expected_lease:
            try:
                if abs((lease - expected_lease).total_seconds()) > 1:
                    return None
            except Exception:
                return None
        return token
    except Exception as _ve:
        print(f"[幂等] commit 结果复核失败（按未知处理）: {type(_ve).__name__}: {_ve}")
        return None


@db_router.post("/claim_msg")
async def claim_msg(
    msgid: Optional[str] = None,
    instance: Optional[str] = None,
    phone: Optional[str] = None,
    from_me: bool = False,
    event_type: str = "",
    provider_event_id: str = "",
):
    """
    同一 Provider 消息只处理一次。

    与旧实现的区别：
      * 查询、认领、确认都带同一个 instance 范围，避免跨实例误判；
      * "已认领" 与 "已成功处理" 分离（state: received/processing/processed/
        retry_wait/failed），处理卡死可由租约接管；
      * 数据库异常时 fail-closed：绝不返回 fresh=true，避免在无法确认状态时
        继续触发 AI；
      * 己方 echo / ack 事件直接判为非客户消息，不创建认领记录。

    Phase 17.4：新增可选 `provider_event_id`。Provider 有稳定事件 ID 时优先
    用它（`evt:<instance>:<event_id>`）；没有时沿用 `instance:msgid`；两者
    都没有时保持原放行行为（明确降级，不制造假幂等）。旧调用方无需改动。
    """
    # 状态回执（ack）不是客户消息，直接判为非客户消息。
    # 注意：message_create 是「己方发送」事件，必须放行——它要走 Switch 的
    # 「自己发送」分支入库；误拦会导致手机直发的消息在 CRM 里消失。
    if from_me or str(event_type or "").lower() in (
            "message_ack", "ack", "message_reaction"):
        return {"fresh": False, "reason": "own_event", "state": "ignored",
                "event_type": event_type or ("message_create" if from_me else "")}

    instance = (instance or "").strip()
    from common_func.message_identity import resolve_identity, is_event_id_configured
    if is_event_id_configured(provider_event_id):
        print(f"[幂等] provider_event_id 格式非法，降级使用 msgid: "
              f"{str(provider_event_id)[:40]!r}")
    identity = resolve_identity(instance=instance, msgid=msgid,
                                provider_event_id=provider_event_id)
    if not identity["usable"]:
        # 没有稳定 ID 时无法判重；保持旧行为放行，但标明原因便于排查。
        print(f"[幂等] 缺少 msgid/provider_event_id，无法去重（保持放行）"
              f"instance={instance!r} phone={phone!r} event_type={event_type!r}")
        return {"fresh": True, "reason": "no_msgid",
                "identity_source": identity["source"]}

    key = identity["key"]
    now = datetime.now()
    lease_until = now + timedelta(seconds=CLAIM_LEASE_SECONDS)
    ttl_missing = int(os.getenv("CLAIM_MSG_RETRY_MISSING_SECONDS", "600"))
    # Phase 16 · P1：commit 结果不确定时，用"期望的 claim_token + lease"回查，
    # 能证明本次认领已落库才返回 fresh，否则 fail-closed。
    expected_token: Optional[int] = None

    try:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(MSG_SEEN_DDL)
                await cursor.execute(
                    "INSERT IGNORE INTO msg_seen (msgid, confirmed, instance, state, attempts) "
                    "VALUES (%s,0,%s,'received',0)", (key, instance))
                inserted = cursor.rowcount == 1

                if inserted:
                    await cursor.execute(
                        "UPDATE msg_seen SET state='processing', attempts=attempts+1, "
                        "claim_version=claim_version+1, lease_until=%s, updated_at=NOW(3) "
                        "WHERE msgid=%s", (lease_until, key))
                    await cursor.execute(
                        "SELECT claim_version FROM msg_seen WHERE msgid=%s", (key,))
                    token = int(((await cursor.fetchone()) or {}).get("claim_version") or 1)
                    expected_token = token
                    await connection.commit()
                    return {
                        "fresh": True, "reason": "new", "state": "processing",
                        "claim_token": token, "lease_seconds": CLAIM_LEASE_SECONDS,
                        "identity_source": identity["source"],
                    }

                await cursor.execute(
                    "SELECT state, confirmed, lease_until, attempts, created_at, claim_version "
                    "FROM msg_seen WHERE msgid=%s", (key,))
                seen = await cursor.fetchone() or {}
                await connection.commit()

        state = str(seen.get("state") or "")
        attempts = int(seen.get("attempts") or 0)
        confirmed = bool(seen.get("confirmed"))
        lease = seen.get("lease_until")
        version = int(seen.get("claim_version") or 0)

        if confirmed or state == "processed":
            print(f"[幂等] 已处理，忽略重复: {key}")
            return {"fresh": False, "reason": "duplicate", "state": "processed"}

        if state == "processing" and lease and lease > now:
            return {"fresh": False, "reason": "in_progress", "state": "processing"}

        # 恢复查询必须带与认领相同的范围，避免跨实例误判。
        # Phase 17.5：archive 有 instance 后按 (instance, msgid) 精确恢复；
        # 历史 NULL 行不猜测归属（可能重处理，但不会恢复错消息）。
        archive_sql = None
        archive_args: list = []
        if identity["provider_message_id"]:
            archive_sql = "SELECT id FROM chat_history_archive WHERE msgid=%s"
            archive_args = [identity["provider_message_id"]]
            if identity["instance"] and _archive_instance_enabled():
                archive_sql += " AND instance=%s"
                archive_args.append(identity["instance"])
            elif phone:
                archive_sql += " AND phone_number=%s"
                archive_args.append(phone)
            archive_sql += " LIMIT 1"
        archived = None
        if archive_sql:
            async with get_db_connection() as connection:
                async with connection.cursor(aiomysql.DictCursor) as cursor:
                    try:
                        await cursor.execute(archive_sql, tuple(archive_args))
                    except Exception as _schema_err:
                        # 配置说“有 instance 列”，但库还没迁移：降级为按 msgid
                        # 恢复，不能让整条重投路径 503（否则消息只能等人工补）。
                        if ("instance" in archive_sql
                                and "Unknown column 'instance'" in str(_schema_err)):
                            archive_sql = ("SELECT id FROM chat_history_archive "
                                           "WHERE msgid=%s LIMIT 1")
                            archive_args = [identity["provider_message_id"]]
                            await cursor.execute(archive_sql, tuple(archive_args))
                        else:
                            raise
                    archived = await cursor.fetchone()

        if archived:
            await _confirm_msg_seen(identity["provider_message_id"], instance)
            print(f"[幂等] archive 已存在，claim 标 processed: {key}")
            return {"fresh": False, "reason": "already_archived", "state": "processed"}

        if attempts >= CLAIM_MAX_ATTEMPTS:
            async with get_db_connection() as connection:
                async with connection.cursor() as cursor:
                    await cursor.execute(
                        "UPDATE msg_seen SET state='failed', last_error='max_attempts', "
                        "lease_until=NULL, updated_at=NOW(3) WHERE msgid=%s", (key,))
                await connection.commit()
            return {"fresh": False, "reason": "max_attempts", "state": "failed"}

        age = 0.0
        if seen.get("created_at"):
            try:
                age = (now - seen["created_at"]).total_seconds()
            except Exception:
                age = 0.0

        can_retry = (
            state in ("retry_wait", "failed")
            or (state == "processing" and (not lease or lease <= now))
            or (state in ("received", "") and age >= ttl_missing)
        )
        if not can_retry:
            print(f"[幂等] 重复消息已忽略: {key} state={state}")
            return {"fresh": False, "reason": "duplicate", "state": state or "unknown"}

        # 租约恢复：用 claim_version 做 fencing，抢输的一方返回 duplicate
        async with get_db_connection() as connection:
            async with connection.cursor() as cursor:
                await cursor.execute(
                    "UPDATE msg_seen SET state='processing', attempts=attempts+1, "
                    "claim_version=claim_version+1, lease_until=%s, last_error=NULL, "
                    "updated_at=NOW(3) WHERE msgid=%s AND claim_version=%s",
                    (lease_until, key, version))
                recovered = cursor.rowcount == 1
                if recovered:
                    expected_token = version + 1
            await connection.commit()

        if not recovered:
            return {"fresh": False, "reason": "race_lost", "state": "processing"}

        print(f"[幂等] 租约恢复重新处理: {key} state={state} attempts={attempts}")
        return {
            "fresh": True, "reason": "recovered", "state": "processing",
            "claim_token": version + 1, "lease_seconds": CLAIM_LEASE_SECONDS,
            "identity_source": identity["source"],
        }
    except Exception as e:
        # Phase 16 · P1：commit 结果不确定（如 commit-ack-lost）时，先回查是否真的
        # 认领成功；能证明成功就继续处理，不能证明才 fail-closed 返回 503。
        confirmed_token = await _verify_claim_committed(key, expected_token, lease_until)
        if confirmed_token:
            print(f"[幂等] commit 结果不确定但已确认落库，继续处理: {key}")
            return {
                "fresh": True, "reason": "commit_confirmed", "state": "processing",
                "claim_token": confirmed_token, "lease_seconds": CLAIM_LEASE_SECONDS,
                "identity_source": identity["source"],
            }
        # fail-closed：数据库不可用时不能声称"已安全认领"，也不能触发 AI。
        print(f"[幂等] 检查失败（fail-closed）: {type(e).__name__}: {e}")
        return JSONResponse(
            status_code=503,
            content={
                "fresh": False,
                "reason": "db_error",
                "retryable": True,
                "detail": f"{type(e).__name__}: {e}"[:200],
            },
        )



# Provider 状态回执 -> Outbox 状态（映射表已迁至 common_func/message_utils.py）
def map_provider_ack(status) -> str:
    """兼容包装：实现已迁至 common_func/message_utils.py。"""
    return _map_provider_ack_impl(status)


@db_router.post("/provider_ack")
async def provider_ack(instance: str = "", msg_id: str = "", status: str = ""):
    """接收 Provider 的送达/已读回执，只更新 Outbox 状态，不发送任何消息。

    accepted / delivered / read / failed 必须区分：API 接受不等于已送达。
    """
    target = map_provider_ack(status)
    if not msg_id or not target:
        return {"ok": False, "reason": "invalid_args",
                "msg_id": msg_id, "status": status}
    try:
        async with get_db_connection() as connection:
            async with connection.cursor() as cursor:
                if target in ("delivered", "read"):
                    # Phase 16 · P1：sending/pending/unknown 阶段也可能先收到 ACK，
                    # 不能丢；delivered/read 单调推进（read 不会被 delivered 覆盖）。
                    if target == "delivered":
                        _from = ("accepted", "delivered", "unknown",
                                 "pending", "sending", "inline_sending")
                    else:
                        _from = ("accepted", "delivered", "read", "unknown",
                                 "pending", "sending", "inline_sending")
                    _ph = ",".join(["%s"] * len(_from))
                    await cursor.execute(
                        f"UPDATE outbox_messages SET status=%s, provider_status=%s, "
                        f"last_provider_check_at=NOW(3) "
                        f"WHERE provider_msg_id=%s AND status IN ({_ph})",
                        (target, target, msg_id, *_from))
                else:
                    # accepted/failed 回执只记录 provider_status，不改投递状态机
                    await cursor.execute(
                        "UPDATE outbox_messages SET provider_status=%s, "
                        "last_provider_check_at=NOW(3) WHERE provider_msg_id=%s",
                        (target, msg_id))
                affected = cursor.rowcount or 0
            await connection.commit()
        return {"ok": True, "updated": affected, "msg_id": msg_id, "state": target}
    except Exception as e:
        print(f"[回执] 更新失败: {type(e).__name__}: {e}")
        return JSONResponse(
            {"ok": False, "reason": "db_error", "detail": str(e)[:200]},
            status_code=503)


@db_router.post("/outbound_origin")
async def record_outbound_origin(
    msgid: str = "", phone: str = "", recipient: str = "", origin: str = "",
):
    """登记一条我方发送的来源（n8n 在拿到 provider 消息号后调用）。

    只接受 ai / human：
      * n8n 发出 AI 回复 → origin=ai
      * 业务员经平台发出 → origin=human
    登记后，6001 收到该消息的 message_create 回显时即可按 msgid 判定来源，
    不再需要靠文本或时间窗口猜测。

    注意：这不是幂等键，也不是发送接口；重复登记只覆盖 origin。
    """
    from common_func.message_origin import HUMAN as _HUMAN, AI as _AI
    if origin not in (_AI, _HUMAN):
        return {"ok": False, "reason": "invalid_origin"}
    if not msgid or not phone or not recipient:
        return {"ok": False, "reason": "missing_param"}
    from common_func.outbound_origin import record as _record
    ok = await _record(msgid, phone, recipient, origin)
    return {"ok": bool(ok), "msgid": msgid, "origin": origin}


async def create_new_chat(userID: str, chat: str, role: str, table: str, conversation_id: Optional[str] = None,
                          recipient: Optional[str] = None,
                          sender_name: Optional[str] = None, filename: Optional[str] = None,
                          quoted_sender: Optional[str] = None, quoted_text: Optional[str] = None,
                          msg_id: Optional[str] = None):
    """插入指定用户的新聊天记录

    sender_name: 群聊里具体是谁发的（可选）。私聊留空即可。
                 传了就会写进 sender_name 字段，CRM 里会在气泡上方显示名字。
    quoted_sender / quoted_text: 引用回复时的原消息（可选），CRM 里显示引用条。
    """

    if table not in _ALLOWED_CHAT_TABLES:
        print(f"[入库] 拒绝未授权 table={table!r}")
        return {"status": "failed", "message": "不支持的 table"}

    # 旧链路也统一带 correlation id，方便和 durable/inbox 对照。
    _corr = _corr_id(recipient or "", msg_id or "")
    # 来源分类（IFP 链路）：role 由 n8n 显式传 user/ai，可直接判定
    _origin_for_message = classify_origin(role)
    print(f"[入库] corr={_corr} user={userID} msg={str(msg_id or '')[:50]} origin={_origin_for_message}")

    # Phase 13：SQL 已迁移到 repositories/messaging/message_write_repository.py
    from repositories.messaging.message_write_repository import MessageWriteRepository
    _write_repo = MessageWriteRepository(get_db_connection)

    # 群消息：把「发送者号码」换成「名字 (号码)」，CRM 里才能分清谁在说话
    sender_name = await _group_sender_name(userID, sender_name, msg_id, recipient or "")
    if userID and str(userID).endswith("@g.us") and sender_name and "@" in str(sender_name):
        try:
            from common_func.group_member import resolve_group_member
            sender_name = await resolve_group_member(sender_name, recipient or "")
        except Exception as _ge:
            print(f"[群成员] 解析失败（忽略）: {_ge}")
            sender_name = str(sender_name).split("@")[0]

    # ===== 补文件名：UltraMsg 会把文档转存成没有扩展名的 S3 链接 =====
    # 前端靠「链接后缀」或「文件名后缀」判断这是什么类型的消息。
    # 链接没后缀 + 文件名空 → 前端判断不出类型，聊天里这条就什么都不显示。
    # 我们发送时是知道真实文件名的，它会先落到 chat_history_archive；
    # 这里按同一个链接把名字抄过来，保证 conversations 也带着文件名。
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

    # ===== 去重：我方发的图片/文件会被 UltraMsg 再回显一条 =====
    # 现象：聊天里一条图片 + 一条「文件 点击查看」，其实是同一条消息。
    # 我们记的那条是 nginx 地址（带 .png 后缀），UltraMsg 回显的是 S3 地址（无后缀）。
    # 两条谁先入库不固定，所以两段都要处理：
    #   ① 进来的这条是「无后缀的 S3 链接」→ 20 秒内已有带后缀的媒体 → 跳过
    #   ② 进来的这条是「带后缀的媒体」  → 把 20 秒内那条无后缀的 S3 回显删掉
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
                # 我们自己的那条到了 → 清掉可能先入库的回显
                _d1, _d2 = await _write_repo.cleanup_media_echo(userID)
                if _d1 or _d2:
                    print(f"[去重] {userID} 清理回显: archive {_d1} / conversations {_d2}")
        except Exception as _de:
            print(f"[去重] 判断失败（按正常入库）: {_de}")

    # ===== 引用：n8n 存的是「被引用那条消息的 msgid」=====
    # 统一走 resolve_quoted_text：直接查 → 回显记录找附近真身 → 按回复时间找最近媒体。
    # 解析不出来就清空，绝不把 true_xxx 这种 id 直接丢给前端（前端只能显示空白引用条）。
    if quoted_text and str(quoted_text).startswith(("true_", "false_")):
        try:
            _ref_time = datetime.now(BUSINESS_TIMEZONE).replace(tzinfo=None)
            async with get_db_connection() as _cr:
                async with _cr.cursor(aiomysql.DictCursor) as _curr:
                    _resolved = await resolve_quoted_text(
                        _curr, str(quoted_text), userID,
                        canonical_recipient(recipient or ""), _ref_time)
            if _resolved:
                quoted_text = _resolved
                print(f"[引用] 按 id 解析: {quoted_text[:60]}")
            else:
                quoted_text = ""
        except Exception as _re:
            print(f"[引用] 按 id 解析失败（忽略）: {_re}")
            quoted_text = ""

    # ===== 补引用信息：CRM 聊天面板读的是 conversations =====
    # n8n 里「客户消息」通常写两次：一次进 chat_history_archive（带引用），
    # 一次进 conversations（不带引用）。结果就是归档里有、面板上没有，引用条永远空。
    # 这里在写 conversations 时按 msgid / 正文 去 archive 把引用抄过来。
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
            return {
            "status": "failed",
            "message": "不能传入空值"
        }
        if table == "conversations":
            recipient = canonical_recipient(recipient or "")
            if not recipient:
                return {"status": "failed", "message": "写入 conversations 必须提供 recipient"}

        # 插入语句完全保留你的原有逻辑   两个表 conversations  sales这两个表格结果相似， 但sales多了个字段conversation_id，根据phone_number和role组合成
        record_id = await _write_repo.insert_chat(
            table=table, phone_number=userID, chat=chat, role=role,
            recipient=recipient, origin=_origin_for_message,
            sender_name=sender_name, filename=filename,
            quoted_sender=quoted_sender, quoted_text=quoted_text,
            msg_id=msg_id, conversation_id=conversation_id)

        # 客户消息 → 自动抽取姓名/邮箱/网站/公司（不依赖模型，客户说了就记）
        # Phase 15.4：8 条客户画像 SQL 已抽到 MessageWriteRepository.merge_extracted_profile。
        # 抽取与消息 INSERT 不共用事务（insert_chat 已在自己的连接里 commit），
        # 但画像 SQL 之间仍是「同一连接、一次 commit」，SQL 顺序与参数保持不变。
        if role in ("user", "customer") and chat and not re.match(r"^https?://", chat.strip()):
            try:
                from common_func.contact_extract import extract_contact_info
                found = extract_contact_info(chat)
                if found:
                    merged = await _write_repo.merge_extracted_profile(userID, found)
                    print(f"[客户资料] 自动提取 {userID}: {merged or ''}")
            except Exception as _ee:
                print(f"[客户资料] 自动提取失败（忽略）: {_ee}")

        # 返回格式完全保留原有逻辑
        return {
            "status": "success",
            "message": chat,
            "record_id": record_id,
            "correlation_id": _corr,
        }
        
    except Error as e:
        return {"status": "error", "message": f"插入错误: {str(e)}"}
    

async def update_singlechat(id: int, value: str):
    from api.dbchat_manage import update_singlechat as _impl
    return await _impl(id, value)
    

    
#***********************send email**********************
    
def send_exmail(
    sender,  # 发件人邮箱（腾讯企业邮箱）
    password,  # 授权码/登录密码
    receivers,  # 收件人邮箱，支持列表（多个收件人）
    subject,  # 邮件标题
    content,  # 邮件正文
    content_type="plain",  # 正文类型：plain（纯文本）、html（HTML格式）
    attachments=None  # 附件路径列表，如 ["file1.pdf", "file2.xlsx"]
):
    """
    腾讯企业邮箱发送邮件函数
    """
    # 1. 构建邮件对象
    msg = MIMEMultipart()  # 支持附件/多内容类型
    msg['From'] = Header(sender, 'utf-8')  # 发件人
    # 收件人处理：列表转字符串（多个收件人用,分隔）
    msg['To'] = Header(",".join(receivers) if isinstance(receivers, list) else receivers, 'utf-8')
    msg['Subject'] = Header(subject, 'utf-8')  # 邮件标题

    # 2. 添加邮件正文
    msg.attach(MIMEText(content, content_type, 'utf-8'))

    # 3. 添加附件（如果有）
    if attachments:
        for file_path in attachments:
            try:
                # 读取附件内容
                with open(file_path, 'rb') as f:
                    att = MIMEText(f.read(), 'base64', 'utf-8')
                    att["Content-Type"] = 'application/octet-stream'
                    # 附件名称（解决中文乱码）
                    att["Content-Disposition"] = f'attachment; filename="{Header(file_path.split("/")[-1], "utf-8")}"'
                    msg.attach(att)
            except Exception as e:
                print(f"添加附件 {file_path} 失败：{e}")

    # 4. 连接 SMTP 服务器并发送邮件
    try:
        # 腾讯企业邮箱 SMTP 配置（SSL 加密）
        smtp_server = "smtp.exmail.qq.com"
        smtp_port = 465
        # 建立 SSL 加密的 SMTP 连接
        server = smtplib.SMTP_SSL(smtp_server, smtp_port)
        # 调试模式（可选，打印交互日志）
        # server.set_debuglevel(1)
        # 登录邮箱
        server.login(sender, password)
        # 发送邮件（收件人需转列表，支持多个）
        server.sendmail(
            sender,
            receivers if isinstance(receivers, list) else [receivers],
            msg.as_string()
        )
        print("邮件发送成功！")
    except smtplib.SMTPException as e:
        print(f"邮件发送失败：{e}")
    finally:
        # 关闭连接
        if 'server' in locals():
            server.quit()


from services.client_infos_service import get_two_days_client_infos  # noqa: E402,F401


async def update_client_email_by_id(record_id: int, value: int):
    """
    根据id修改client_infos表中对应记录的email字段值为1
    :param record_id: 要修改的记录id（整数）
    :return: bool - 修改成功返回True，失败返回False
    """

    try:
        # Phase 15.4：client_infos 的 UPDATE 已迁到
        # LegacyClientRepository.update_email_by_id（同一连接、一次 commit）
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        affected_rows = await LegacyClientRepository(get_db_connection).update_email_by_id(
            record_id, value)

        if affected_rows > 0:
            print(f"成功修改id={record_id}的记录，email字段已设为1（影响行数：{affected_rows}）")
            return True
        else:
            print(f"未找到id={record_id}的记录，或email字段已是1（影响行数：{affected_rows}）")
            return False
    
    except Error as e:
        print(f"修改数据库失败: {e}")
        return False
    

async def send_single_message(session: aiohttp.ClientSession, url: str, data: dict):
    """
    发送单条消息
    """
    try:
        # 使用POST发送表单数据
        async with session.post(url, data=data) as response:
            # 只读取状态码，不读取响应内容（节省时间）
            status = response.status
            
            # 如果需要记录响应，可以读取（但不推荐，影响性能）
            # response_text = await response.text()
            
            if status == 200:
                return f"成功 (状态码: {status})"
            else:
                return f"失败 (状态码: {status})"
                
    except asyncio.TimeoutError:
        return "超时"
    except Exception as e:
        raise e

async def confirm_email_receipt(
    phone_number: str = Query(..., description="客户电话")
):
    from api.dbchat_email import confirm_email_receipt as _impl
    return await _impl(phone_number)





# 配置信息（替换为你的实际信息）
SENDER_EMAIL = os.environ["WHATSAPP_MAIL_SENDER_EMAIL"]
SENDER_PASSWORD = os.environ["WHATSAPP_MAIL_SENDER_PASSWORD"]
# 可选：HTML 格式正文示例
# EMAIL_CONTENT = "<h1>测试邮件</h1><p>这是<b>HTML格式</b>的正文</p>"
# 可选：附件路径（无附件则设为 None）
ATTACHMENTS = None  # 示例：["/Users/test/file.pdf", "/Users/test/data.xlsx"]


# 修改邮件模板，添加确认按钮/链接
EMAIL_HTML_TEMPLATE_WITH_CONFIRM = """
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>当天询盘信息</title>
    <style>
        body {{
            font-family: "Microsoft YaHei", Arial, sans-serif;
            line-height: 1.6;
            margin: 20px;
            color: #000;
        }}
        .title {{
            font-size: 18px;
            font-weight: bold;
            color: #0056b3;
            margin-bottom: 20px;
        }}
        .info-section {{
            margin: 15px 0;
        }}
        .info-label {{
            font-size: 16px;
            font-weight: bold;
            color: #0056b3;
            display: block;
            margin-bottom: 6px;
        }}
        .info-content {{
            font-size: 14px;
            color: #000;
            line-height: 1.8;
        }}
        .json-content {{
            font-family: "Courier New", monospace;
            white-space: pre-wrap;
            word-wrap: break-word;
            background-color: #f8f9fa;
            padding: 8px;
            border-radius: 4px;
            margin: 4px 0;
        }}
        .chat-content {{
            font-size: 14px;
            color: #000;
            white-space: pre-wrap;
            word-wrap: break-word;
            line-height: 1.8;
        }}
        .confirm-section {{
            margin: 30px 0;
            padding: 20px;
            background-color: #e8f4fd;
            border-radius: 8px;
            text-align: center;
            border: 1px solid #0056b3;
        }}
        .confirm-button {{
            display: inline-block;
            background-color: #0056b3;
            color: white !important;
            text-decoration: none;
            padding: 12px 30px;
            font-size: 16px;
            font-weight: bold;
            border-radius: 5px;
            margin: 10px 0;
            transition: background-color 0.3s;
        }}
        .confirm-button:hover {{
            background-color: #003d82;
        }}
        .confirm-link {{
            color: #0056b3;
            text-decoration: underline;
            font-size: 14px;
        }}
        .footer {{
            margin-top: 30px;
            padding-top: 10px;
            border-top: 1px solid #ddd;
            font-size: 12px;
            color: #666;
            text-align: center;
        }}
    </style>
</head>
<body>
    <div class="title">当天询盘信息</div>
    
    <div class="info-section">
        <span class="info-label">客户电话：</span>
        <span class="info-content">{phone_number}</span>
    </div>

    <div class="info-section">
        <span class="info-label">客户信息：</span>
        <span class="info-content">{user_info}</span>
    </div>

    <div class="info-section">
        <span class="info-label">项目信息：</span>
        <div class="info-content json-content">{project_info}</div>
    </div>

    <div class="info-section">
        <span class="info-label">对话历史：</span>
        <div class="chat-content">{chat_history}</div>
    </div>

    <!-- 邮件确认区域 -->
    <div class="confirm-section">
        <p style="font-size: 14px; margin-bottom: 10px;">请确认您已收到此邮件：</p>
        <a href="{confirm_url}" class="confirm-button" target="_blank">✅ 确认收到邮件</a>
        <p style="font-size: 12px; margin-top: 10px; color: #666;">
            点击上方按钮确认收到邮件，或复制以下链接到浏览器打开：<br>
            <a href="{confirm_url}" class="confirm-link">{confirm_url}</a>
        </p>
    </div>

    <div class="footer">
        此邮件由系统自动发送，请勿直接回复。<br>
        如果您有任何问题，请联系技术支持。
    </div>
</body>
</html>
"""


from distributor import email_distributor
async def daily_email():
    """
    发送每日邮件并记录到email_manage表
    公平分配给6个业务员
    """
    try:
        results = await get_two_days_client_infos()  # List[dict]
        
        if len(results) == 0:  # List[dict]
            return {
                "status": "success", 
                "message": "今天没有收到新询盘",
                "data": {
                    "total_clients": 0,
                    "sent_count": 0,
                    "distribution_details": []
                }
            }
        
        # 初始化统计变量
        sent_count = 0
        distribution_details = []  # 详细记录每个客户的分配情况
        failed_clients = []  # 记录发送失败的客户
        
        # 构建API基础URL（根据你的实际部署地址修改）
        base_url = "http://81.70.25.72:6001"  
        
        for client in results:
            # 跳过没有邮箱的客户
            if client['email'] == 0 and client['phone_number'].endswith('c.us'):
                phone_number = client.get('phone_number', '')
                
                try:
                    # 构建确认链接
                    confirm_url = f"{base_url}/db/email/confirm?phone_number={phone_number}"
                    
                    # 生成HTML内容
                    html_content = EMAIL_HTML_TEMPLATE_WITH_CONFIRM.format(
                        phone_number=phone_number,
                        user_info=client.get('user_info', '暂时未获取客户信息'),
                        project_info=str(client.get('project_info', "暂时未获取项目信息")),
                        chat_history=client['chat_history'],
                        confirm_url=confirm_url
                    )
                    
                    # 判断收件人列表和主题
                    if client['web'] == 'isemc':
                        # 确定业务员邮箱
                        if client['phone_number'].startswith('62'):  # 取前两位号码判断 62为印尼号码
                            business_email = 'crystal.zhang@isemc.com'
                            recipient_name = 'crystal.zhang'
                            is_special_case = True
                            special_reason = '印尼号码'
                            # 🔧 添加这部分：检查是否已分配过
                            record = await get_recipient_by_phone(phone_number=phone_number)
                            if not record:
                                # 第一次分配：插入email_manage记录
                                await insert_email_record(phone_number, recipient_name)
                            
                            # 🔧 更新client_infos.email字段为1，避免重复发送
                            await update_client_email_by_id(record_id=client['id'], value=1)
                        else:
                            # 查询email_manage表
                            record = await get_recipient_by_phone(phone_number=phone_number)
                            if record:
                                business_email = record.get('recipient') + '@isemc.com'
                                recipient_name = record.get('recipient')
                                is_special_case = False
                                special_reason = None
                                await update_client_email_by_id(record_id=client['id'], value=1)
                            else:
                                business_email = email_distributor.get_next_business_email()
                                recipient_name = business_email.split('@')[0]
                                is_special_case = False
                                special_reason = None
                                await insert_email_record(phone_number, recipient_name)
                                await update_client_email_by_id(record_id=client['id'], value=1)
                        
                        # 设置收件人列表：业务员 + 抄送邮箱
                        receivers = [business_email, "info@isemc.com"]
                        subject = f"isemc询盘-客户{phone_number}"
                        web_source = 'isemc'
                        

                        
                    elif client['web'] == 'wiliang':
                        # 确定业务员邮箱
                        if client['phone_number'].startswith('62'):  # 取前两位号码判断 62为印尼号码
                            business_email = 'crystal.zhang@isemc.com'
                            recipient_name = 'crystal.zhang'
                            is_special_case = True
                            special_reason = '印尼号码'
                            # 🔧 添加这部分：检查是否已分配过
                            record = await get_recipient_by_phone(phone_number=phone_number)
                            if not record:
                                # 第一次分配：插入email_manage记录
                                await insert_email_record(phone_number, recipient_name)
                            
                            # 🔧 更新client_infos.email字段为1，避免重复发送
                            await update_client_email_by_id(record_id=client['id'], value=1)
                        else:
                            record = await get_recipient_by_phone(phone_number=phone_number)
                            if record:
                                business_email = record.get('recipient') + '@isemc.com'
                                recipient_name = record.get('recipient')
                                is_special_case = False
                                special_reason = None
                                await update_client_email_by_id(record_id=client['id'], value=1)
                            else:
                                business_email = email_distributor.get_next_business_email()
                                recipient_name = business_email.split('@')[0]
                                is_special_case = False
                                special_reason = None
                                await insert_email_record(phone_number, recipient_name)
                                await update_client_email_by_id(record_id=client['id'], value=1)
                        
                        # 设置收件人列表：业务员 + 抄送邮箱
                        receivers = [business_email, "info@wiliang.com"]
                        subject = f"wiliang询盘-客户{phone_number}"
                        web_source = 'wiliang'
                        

                        
                    else:
                        # 未知的web来源，记录但不处理
                        failed_clients.append({
                            "phone_number": phone_number,
                            "web_source": client.get('web', 'unknown'),
                            "reason": "未知的web来源"
                        })
                        continue
                    
                    # 发送邮件
                    send_exmail(
                        sender=SENDER_EMAIL,
                        password=SENDER_PASSWORD,
                        receivers=receivers,
                        subject=subject,
                        content=html_content,
                        content_type="html",
                        attachments=ATTACHMENTS
                    )
                    
                    # 发送成功，记录详细信息
                    sent_count += 1
                    
                    # 构建详细的分配记录
                    detail = {
                        "phone_number": phone_number,
                        "web_source": web_source,
                        "assigned_to": recipient_name,
                        "assigned_email": business_email,
                        "cc_emails": receivers[1:] if len(receivers) > 1 else [],
                        "subject": subject,
                        "is_special_case": is_special_case,
                        "special_reason": special_reason,
                        "send_status": "success",
                        "send_time": datetime.now().isoformat()
                    }
                    distribution_details.append(detail)
                    
                    # 如果是新分配的客户，记录分配时间
                    
                except Exception as e:
                    # 记录发送失败的客户
                    error_msg = f"发送失败: {str(e)}"

                    
                    failed_clients.append({
                        "phone_number": phone_number,
                        "web_source": client.get('web', 'unknown'),
                        "reason": error_msg,
                        "assigned_to": recipient_name if 'recipient_name' in locals() else None
                    })
                    
                    # 继续处理下一个客户
                    continue
        
        # 获取分配统计
        stats = email_distributor.get_stats()
        
        # 构建详细的响应
        response_data = {
            "status": "success",
            "message": f"成功发送{sent_count}封邮件，失败{len(failed_clients)}封",
            "data": {
                "total_clients": len(results),
                "sent_count": sent_count,
                "failed_count": len(failed_clients),
                "distribution_stats": stats,
                "distribution_details": distribution_details,
                "failed_details": failed_clients if failed_clients else None
            }
        }
        
        # 如果有失败的情况，添加警告信息
        if failed_clients:
            response_data["warning"] = f"有{len(failed_clients)}个客户邮件发送失败，请检查日志"
        
        # 记录操作日志
        
        return response_data
        
    except Exception as e:
        error_msg = f"发送邮件错误: {str(e)}"

        return {
            "status": "error", 
            "message": error_msg,
            "data": {
                "total_clients": 0,
                "sent_count": 0,
                "distribution_details": []
            }
        }
    
async def record_sales(conversation_id: str, clue_data: ClueInsertRequest):
    """兼容导出；实现见 api.dbchat_sales。"""
    from api.dbchat_sales import record_sales as _impl
    return await _impl(conversation_id, clue_data)


async def update_name(phone: str, instanceid: str, token: str, recipient: str):
    """兼容导出；实现见 api.dbchat_sales。"""
    from api.dbchat_sales import update_name as _impl
    return await _impl(phone, instanceid, token, recipient)


def extract_user_info(user_info):
    """
    从 user_info 中提取 Name, Email, Website
    支持字段缺失、顺序不同等情况
    """
    result = {
        'name': None,
        'email': None,
        'website': None
    }
    
    # 提取 Name - 匹配 Name: 后面跟着非逗号的内容
    name_match = re.search(r'Name:\s*([^,]+)', user_info, re.IGNORECASE)
    if name_match:
        result['name'] = name_match.group(1).strip()
    
    # 提取 Email - 匹配 Email: 后面跟着非逗号的内容
    email_match = re.search(r'Email:\s*([^,\s]+)', user_info, re.IGNORECASE)
    if email_match:
        result['email'] = email_match.group(1).strip()
    
    # 提取 Website - 匹配 Website: 后面跟着任意内容（到结尾或下一个逗号）
    website_match = re.search(r'Website:\s*([^,]+?)(?:,|$)', user_info, re.IGNORECASE)
    if website_match:
        result['website'] = website_match.group(1).strip()
    
    return result



async def sync_userinfo():
    from api.dbchat_sync import sync_userinfo as _impl
    return await _impl()


# ==================== 客户首次建联记录（独立函数，尽量不碰主流程） ====================
_POLL_ORDER = ['elian', 'ethan', 'johnny', 'flori', 'elian', 'ethan', 'johnny',
               'elian', 'ethan', 'elian']
_POLL_NAME_MAP = {
    'ethan.dai': 'ethan', 'ethan': 'ethan', 'Ethan': 'ethan',
    'flori.fan': 'flori', 'flori': 'flori', 'Flori': 'flori',
    'johnny': 'johnny', 'Johnny': 'johnny',
    'elian.zhu': 'elian', 'elian': 'elian', 'Elian': 'elian',
}

# 轮询常量已统一到 api/client.py 的 POLL_ORDER 
async def record_first_contact(phone: str, recipient: str) -> None:
    """
    客户第一次发消息进来时记一条 first_contact，并把 sales_round 定位到这个业务员。
    - 只有接入 AI（new_client.ai_state = 1）的客户才记
    - INSERT IGNORE + UNIQUE(phone) → 同一个号码永远只记一次
    - 全程 try/except，任何失败都只打日志，绝不影响主流程
    """
    try:
        # ① 是否接入 AI
        ai_on = True
        try:
            async with get_db_connection() as ac:
                async with ac.cursor(aiomysql.DictCursor) as acur:
                    await acur.execute(
                        "SELECT ai_state FROM new_client WHERE phone_number = %s LIMIT 1",
                        (phone,))
                    ar = await acur.fetchone()
                    if ar is not None:
                        ai_on = int(ar.get("ai_state") or 0) == 1
        except Exception as e:
            print(f"[建联] 查 ai_state 失败（按接入处理）: {e}")

        if not ai_on:
            print(f"[建联] {phone} 未接入 AI，跳过建联记录")
            return

        # ② 写建联记录
        new_id = 0
        async with get_db_connection() as fc:
            async with fc.cursor() as fcur:
                await fcur.execute(
                    "INSERT IGNORE INTO first_contact "
                    "(phone_number, recipient, first_message_time, source) "
                    "VALUES (%s, %s, NOW(), 'whatsapp')",
                    (phone, recipient or ""))
                new_id = fcur.lastrowid or 0
                await fc.commit()
                if not fcur.rowcount:
                    print(f"[建联] {phone} 之前已记录过，跳过")
                    return
                print(f"[建联] 新客户首次建联: {phone} -> {recipient} (id={new_id})")

        # ③ 指针推进统一由 common_func/client_data.py::sync_to_customers()
        #    （新客户第一次写进 customers 表时 +1）负责。
        #    这里以前还有一段「建联即分配 → 把 round_pos 定位到该业务员」的逻辑，
        #    但它和 +1 递增的语义冲突（index('elian') 永远返回 0，会把指针拉回去），
        #    而且这个函数目前没有任何调用方，已删除，避免两套规则混用。
        print(f"[建联] 已完成 {phone} 的建联记录（轮询指针由 sync_to_customers 统一推进）")
    except Exception as e:
        print(f"[建联] 记录失败（不影响主流程）: {e}")
