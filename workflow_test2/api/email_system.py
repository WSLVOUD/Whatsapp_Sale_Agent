"""
腾讯企业邮件系统 — IMAP IDLE 实时监控 + SMTP 发送 + WebSocket 推送
IMAP: imap.exmail.qq.com:993 (SSL)
SMTP: smtp.exmail.qq.com:465 (SSL)
"""
import asyncio
import base64
import email
import json
import os
import smtplib
import time as time_module
from contextlib import asynccontextmanager
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email import encoders
from email.header import decode_header
from email.utils import parsedate_to_datetime
from typing import Dict, Optional

import aioimaplib
from fastapi import APIRouter, Query, Form, UploadFile, File, Depends
from fastapi.responses import Response
from api.internal_auth import require_internal_token
from pydantic import BaseModel

from api.websocket import manager

# ============ 配置 ============
IMAP_HOST = "imap.exmail.qq.com"
IMAP_PORT = 993
SMTP_HOST = "smtp.exmail.qq.com"
SMTP_PORT = 465
MAX_EMAILS = 150
INBOX_CACHE_TTL = 45  # 收件箱缓存有效期（秒），新邮件到达时自动失效

email_router = APIRouter(
    prefix="/email",
    tags=["企业邮箱系统"],
)

# ============ 凭证管理 ============
_users_email_cache: Dict[str, dict] = {}
_users_file = os.path.join(os.path.dirname(__file__), "..", "users.json")


def _load_user_email(recipient: str) -> Optional[dict]:
    global _users_email_cache
    if recipient in _users_email_cache:
        return _users_email_cache[recipient]
    try:
        with open(_users_file, "r", encoding="utf-8") as f:
            users = json.load(f)
        for u in users:
            name = u.get("name", "")
            eu = u.get("email_user", "")
            ec = u.get("email_auth_code", "")
            _users_email_cache[name] = {"email_user": eu, "email_auth_code": ec}
        return _users_email_cache.get(recipient)
    except Exception:
        return None


# ============ IMAP 连接 ============
_imap_conns: Dict[str, aioimaplib.IMAP4_SSL] = {}       # 共享连接池（poll + inbox 共用）
_imap_locks: Dict[str, asyncio.Lock] = {}                 # 序列化访问
_monitor_tasks: Dict[str, asyncio.Task] = {}

# 收件箱缓存（减少重复 IMAP 查询，新邮件到达时自动失效）
_inbox_cache: Dict[str, dict] = {}  # key: "recipient:page:page_size" → {"data": ..., "ts": float}


def _clear_inbox_cache(recipient: str = None):
    """清除收件箱缓存。recipient 为 None 时清除所有"""
    global _inbox_cache
    if recipient is None:
        _inbox_cache.clear()
    else:
        prefix = f"{recipient}:"
        keys = [k for k in _inbox_cache if k.startswith(prefix)]
        for k in keys:
            _inbox_cache.pop(k, None)


def _get_lock(recipient: str) -> asyncio.Lock:
    if recipient not in _imap_locks:
        _imap_locks[recipient] = asyncio.Lock()
    return _imap_locks[recipient]


async def _get_imap(recipient: str) -> Optional[aioimaplib.IMAP4_SSL]:
    """获取或创建共享 IMAP 连接（poll 和 inbox 共用，通过 lock 序列化访问）"""
    conn = _imap_conns.get(recipient)
    if conn:
        try:
            if conn.get_state() != 'LOGOUT':
                return conn
        except Exception:
            pass
        await _close_imap(recipient)

    creds = _load_user_email(recipient)
    if not creds or not creds["email_user"] or not creds["email_auth_code"]:
        return None

    try:
        conn = aioimaplib.IMAP4_SSL(host=IMAP_HOST, port=IMAP_PORT, timeout=15)
        await conn.wait_hello_from_server()
        await conn.login(creds["email_user"], creds["email_auth_code"])
        await conn.select('INBOX')
        _imap_conns[recipient] = conn
        return conn
    except Exception as e:
        print(f"[EMAIL] IMAP 连接失败 ({recipient}): {e}")
        return None


async def _close_imap(recipient: str):
    conn = _imap_conns.pop(recipient, None)
    if conn:
        try:
            await conn.logout()
        except Exception:
            pass


@asynccontextmanager
async def _with_imap(recipient: str):
    """序列化访问共享 IMAP 连接（poll 和 inbox 互斥，避免并发冲突）"""
    lock = _get_lock(recipient)
    async with lock:
        conn = await _get_imap(recipient)
        yield conn


# ============ 邮件解析 ============

def _extract_literal(fetch_lines: list) -> bytes:
    """
    从 aioimaplib fetch 响应中提取纯文本/邮件数据。
    aioimaplib 返回的 lines 中文本可能是 bytes 或 bytearray。
    响应格式:
      [0] FETCH状态行  e.g. b'9 FETCH (BODY[] {141900}'
      [1..] 文本数据 (bytearray 或 bytes, 可能跨多行)
      [-2] FLAGS + ')'  e.g. b' FLAGS (\\Seen))'  或独立的 b')'
      [-1] TAG OK       e.g. b'FETCH Completed'
    """
    data_parts = []
    skip_first = True
    for line in fetch_lines:
        # aioimaplib 返回的可能是 bytes 或 bytearray
        if not isinstance(line, (bytes, bytearray)):
            continue
        if skip_first:
            skip_first = False
            continue
        stripped = line.strip()
        # 跳过 TAG OK 状态行
        if stripped.endswith(b'FETCH Completed.'):
            continue
        # 跳过 FLAGS 行 (包含了闭合括号)
        if stripped.startswith(b'FLAGS'):
            continue
        # 跳过孤立的 ')' 闭合括号
        if stripped == b')':
            continue
        data_parts.append(bytes(line))
    return b''.join(data_parts)


def _decode_hdr(value) -> str:
    if value is None:
        return ""
    try:
        parts = decode_header(value)
        result = []
        for p, cs in parts:
            if isinstance(p, bytes):
                result.append(p.decode(cs or "utf-8", errors="replace"))
            else:
                result.append(str(p))
        return "".join(result)
    except Exception:
        return str(value)


def _parse_full_email(raw_bytes: bytes) -> dict:
    msg = email.message_from_bytes(raw_bytes)

    subject = _decode_hdr(msg.get("Subject", "(无主题)"))
    from_ = _decode_hdr(msg.get("From", ""))
    to_ = _decode_hdr(msg.get("To", ""))
    date_str = ""
    try:
        dt = parsedate_to_datetime(msg.get("Date"))
        if dt:
            date_str = dt.isoformat()
    except Exception:
        date_str = msg.get("Date", "")

    body_text = ""
    body_html = ""
    attachments = []

    if msg.is_multipart():
        for part in msg.walk():
            ct = part.get_content_type()
            cd = str(part.get("Content-Disposition", ""))
            if "attachment" in cd:
                fname = _decode_hdr(part.get_filename() or "未命名附件")
                payload = part.get_payload(decode=True)
                attachments.append({
                    "filename": fname,
                    "size": len(payload) if payload else 0,
                })
            elif ct == "text/plain" and "attachment" not in cd:
                try:
                    payload = part.get_payload(decode=True)
                    if payload:
                        body_text += payload.decode(
                            part.get_content_charset() or "utf-8", errors="replace")
                except Exception:
                    pass
            elif ct == "text/html" and "attachment" not in cd:
                try:
                    payload = part.get_payload(decode=True)
                    if payload:
                        body_html += payload.decode(
                            part.get_content_charset() or "utf-8", errors="replace")
                except Exception:
                    pass
    else:
        ct = msg.get_content_type()
        try:
            payload = msg.get_payload(decode=True)
            if payload:
                decoded = payload.decode(
                    msg.get_content_charset() or "utf-8", errors="replace")
                if ct == "text/html":
                    body_html = decoded
                else:
                    body_text = decoded
        except Exception:
            pass

    return {
        "subject": subject,
        "from": from_,
        "to": to_,
        "date": date_str,
        "body_text": body_text[:5000],
        "body_html": body_html[:10000],
        "has_attachments": len(attachments) > 0,
        "attachments": attachments,
    }


# ============ WebSocket 推送 ============

async def _push_email(recipient: str, email_data: dict):
    await manager.broadcast_to_recipient(recipient, {
        "type": "new_email",
        "email": email_data,
    })


# ============ 新邮件监听 (轮询方案) ============

async def _poll_loop(recipient: str):
    """
    轮询监听新邮件：每30秒检查 UNSEEN。
    与收件箱共用 IMAP 连接，通过 Lock 避免并发冲突。
    """
    print(f"[EMAIL] 监听启动: {recipient}")
    last_seen_uids: set = set()
    lock = _get_lock(recipient)

    while True:
        try:
            async with lock:
                conn = await _get_imap(recipient)
                if not conn:
                    await asyncio.sleep(30)
                    continue

                # NOOP 保持连接活跃
                try:
                    await conn.noop()
                except Exception:
                    _imap_conns.pop(recipient, None)
                    await asyncio.sleep(30)
                    continue

                # 查询未读
                sr = await conn.search('UNSEEN')
                if sr.result == 'OK':
                    current_uids = set()
                    if sr.lines and sr.lines[0]:
                        current_uids = set(sr.lines[0].decode().split())

                    new_uids = current_uids - last_seen_uids
                    if new_uids:
                        print(f"[EMAIL] 检测到 {len(new_uids)} 封新邮件 ({recipient})")
                        _clear_inbox_cache(recipient)  # 有新邮件 → 缓存失效
                        for uid in sorted(new_uids):
                            try:
                                fr = await conn.fetch(uid, '(BODY.PEEK[])')
                                if fr.result == 'OK' and fr.lines:
                                    raw = _extract_literal(fr.lines)
                                    edata = _parse_full_email(raw)
                                    edata["uid"] = uid.decode() if isinstance(uid, bytes) else uid
                                    print(f"[EMAIL] 新邮件 → {recipient}: {edata['subject'][:50]}")
                                    await _push_email(recipient, edata)
                                    # 新邮件 → 后台把项目内容总结进客户右栏
                                    try:
                                        from api.email_project import summarize_email_by_sender
                                        asyncio.create_task(summarize_email_by_sender(
                                            edata.get("from", ""), edata.get("subject", ""),
                                            edata.get("body_text", "")))
                                    except Exception as ee:
                                        print(f"[EMAIL] 触发项目总结失败（忽略）: {ee}")
                            except Exception as fe:
                                print(f"[EMAIL] 获取新邮件 {uid} 失败: {fe}")

                    last_seen_uids = current_uids

        except asyncio.CancelledError:
            print(f"[EMAIL] 监听取消: {recipient}")
            break
        except Exception as e:
            print(f"[EMAIL] 监听异常 ({recipient}): {e}")

        await asyncio.sleep(30)


def start_email_monitor(recipient: str):
    if recipient in _monitor_tasks and not _monitor_tasks[recipient].done():
        return
    _monitor_tasks[recipient] = asyncio.create_task(_poll_loop(recipient))


def stop_email_monitor(recipient: str):
    task = _monitor_tasks.pop(recipient, None)
    if task and not task.done():
        task.cancel()
    _imap_conns.pop(recipient, None)


# ============ API ============

class SendEmailRequest(BaseModel):
    recipient: str
    to: str
    subject: str
    body: str
    attachments: list = []


@email_router.get("/inbox")
async def get_inbox(
    recipient: str = Query(...),
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=50),
):
    """收件箱（分页，最新在前，最多150条）—— 带缓存，45 秒内重复请求直接返回"""
    cache_key = f"{recipient}:{page}:{page_size}"

    # 命中缓存 → 直接返回（省去 IMAP 往返）
    cached = _inbox_cache.get(cache_key)
    if cached and (time_module.time() - cached["ts"]) < INBOX_CACHE_TTL:
        return cached["data"]

    try:
        async with _with_imap(recipient) as conn:
            if not conn:
                return {"status": "error", "message": "无法连接邮箱，请检查配置", "emails": [], "total": 0}

            sr = await conn.search('ALL')
            if sr.result != 'OK':
                return {"status": "error", "message": "搜索失败", "emails": [], "total": 0}

            all_ids = sr.lines[0].decode().split() if sr.lines and sr.lines[0] else []
            total = min(len(all_ids), MAX_EMAILS)

            if total == 0:
                return {"status": "success", "emails": [], "total": 0, "page": 1, "page_size": page_size, "total_pages": 0}

            total_pages = max(1, (total + page_size - 1) // page_size)
            page = min(page, total_pages)
            recent = all_ids[-MAX_EMAILS:] if len(all_ids) > MAX_EMAILS else all_ids
            recent.reverse()

            start = (page - 1) * page_size
            end = min(start + page_size, total)
            page_ids = recent[start:end]

            emails = []
            for uid in page_ids:
                try:
                    fr = await conn.fetch(uid, '(BODY.PEEK[HEADER.FIELDS (SUBJECT FROM TO DATE)] FLAGS)')
                    if fr.result == 'OK':
                        emails.append(_parse_header_only(fr, uid))
                except Exception:
                    pass

            result = {
                "status": "success",
                "emails": emails,
                "total": total,
                "page": page,
                "page_size": page_size,
                "total_pages": total_pages,
            }
            # 写入缓存
            _inbox_cache[cache_key] = {"data": result, "ts": time_module.time()}
            return result
    except Exception as e:
        _imap_conns.pop(recipient, None)
        return {"status": "error", "message": str(e), "emails": [], "total": 0}


def _parse_header_only(fr, uid: str) -> dict:
    """从 FETCH HEADER.FIELDS 响应中提取邮件摘要"""
    subject, from_, to_, date_str = "(无主题)", "", "", ""
    seen = False

    # FLAGS 可能在任意一行（通常是独立的一行 FLAGS (\Seen)) ）
    for line in fr.lines:
        if isinstance(line, (bytes, bytearray)) and b'\\Seen' in bytes(line):
            seen = True
            break

    # 提取纯文本（跳过 FETCH 状态行、) 闭合、TAG OK 行）
    literal = _extract_literal(fr.lines).decode("utf-8", errors="replace")

    for line in literal.split('\r\n'):
        low = line.lower()
        if low.startswith('subject:'):
            subject = _decode_hdr(line[8:].strip())
        elif low.startswith('from:'):
            from_ = _decode_hdr(line[5:].strip())
        elif low.startswith('to:'):
            to_ = _decode_hdr(line[3:].strip())
        elif low.startswith('date:'):
            try:
                dt = parsedate_to_datetime(line[5:].strip())
                date_str = dt.isoformat() if dt else line[5:].strip()
            except Exception:
                date_str = line[5:].strip()

    return {"uid": uid, "subject": subject, "from": from_, "to": to_, "date": date_str, "seen": seen}


@email_router.get("/detail")
async def get_email_detail(
    recipient: str = Query(...),
    uid: str = Query(...),
):
    """单封邮件详情"""
    try:
        async with _with_imap(recipient) as conn:
            if not conn:
                return {"status": "error", "message": "无法连接邮箱"}

            fr = await conn.fetch(uid, '(BODY.PEEK[])')
            if fr.result != 'OK':
                return {"status": "error", "message": "获取失败"}
            raw = _extract_literal(fr.lines)
            data = _parse_full_email(raw)
            data["uid"] = uid

            # 标记为已读
            try:
                await conn.store(uid, '+FLAGS', '(\\Seen)')
            except Exception:
                pass

            # 打开邮件时顺手把项目内容总结进客户右栏（后台跑，不拖慢接口）
            try:
                from api.email_project import summarize_email_by_sender
                asyncio.create_task(summarize_email_by_sender(
                    data.get("from", ""), data.get("subject", ""),
                    data.get("body_text", "")))
            except Exception as ee:
                print(f"[EMAIL] 触发项目总结失败（忽略）: {ee}")

            return {"status": "success", "email": data}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@email_router.get("/attachment")
async def download_attachment(
    recipient: str = Query(...),
    uid: str = Query(...),
    index: int = Query(0, ge=0, description="附件序号（从0开始）"),
):
    """下载邮件中的指定附件"""
    try:
        async with _with_imap(recipient) as conn:
            if not conn:
                return {"status": "error", "message": "无法连接邮箱"}

            fr = await conn.fetch(uid, '(BODY.PEEK[])')
            if fr.result != 'OK':
                return {"status": "error", "message": "获取邮件失败"}

            raw = _extract_literal(fr.lines)
            msg = email.message_from_bytes(raw)

            attachments = []
            if msg.is_multipart():
                for part in msg.walk():
                    cd = str(part.get("Content-Disposition", ""))
                    if "attachment" in cd:
                        fname = _decode_hdr(part.get_filename() or "未命名附件")
                        payload = part.get_payload(decode=True)
                        content_type = part.get_content_type()
                        attachments.append((fname, payload, content_type))

            if index >= len(attachments):
                return {"status": "error", "message": f"附件序号 {index} 超出范围 (共 {len(attachments)} 个)"}

            fname, payload, content_type = attachments[index]
            if payload is None:
                return {"status": "error", "message": "附件内容为空"}

            # 对中文文件名进行 RFC 5987 编码
            from urllib.parse import quote
            encoded_fname = quote(fname, safe='')

            return Response(
                content=payload,
                media_type=content_type or "application/octet-stream",
                headers={
                    "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_fname}",
                "Content-Length": str(len(payload)),
            },
        )
    except Exception as e:
        return {"status": "error", "message": str(e)}


@email_router.get("/test_inbox")
async def test_inbox(
    email_user: str = Query(..., description="邮箱地址"),
    email_auth_code: str = Query(..., description="授权码"),
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=50),
):
    """
    测试接口: 直接用 email_user + email_auth_code 连接并拉取收件箱。
    绕过 users.json，方便排查是配置问题还是解析问题。
    """
    result = {
        "step": "",
        "status": "",
        "detail": "",
        "emails": [],
        "total": 0,
    }

    # Step 1: 连接 IMAP
    result["step"] = "connect"
    try:
        conn = aioimaplib.IMAP4_SSL(host=IMAP_HOST, port=IMAP_PORT, timeout=15)
        await conn.wait_hello_from_server()
        result["detail"] = "TCP 连接成功"
    except Exception as e:
        result["status"] = "error"
        result["detail"] = f"TCP 连接失败: {e}"
        return result

    # Step 2: 登录
    result["step"] = "login"
    try:
        login_resp = await conn.login(email_user, email_auth_code)
        result["detail"] = f"登录响应: {login_resp.result}"
        if login_resp.result != 'OK':
            result["status"] = "error"
            result["detail"] += f" | lines: {login_resp.lines}"
            await conn.logout()
            return result
    except Exception as e:
        result["status"] = "error"
        result["detail"] = f"登录异常: {e}"
        return result

    # Step 3: 选择 INBOX
    result["step"] = "select"
    try:
        sel_resp = await conn.select('INBOX')
        result["detail"] = f"INBOX 响应: {sel_resp.result} | lines: {sel_resp.lines}"
        if sel_resp.result != 'OK':
            result["status"] = "error"
            await conn.logout()
            return result
    except Exception as e:
        result["status"] = "error"
        result["detail"] = f"SELECT 异常: {e}"
        return result

    # Step 4: 搜索
    result["step"] = "search"
    try:
        sr = await conn.search('ALL')
        if sr.result != 'OK':
            result["status"] = "error"
            result["detail"] = f"搜索失败: {sr.lines}"
            await conn.logout()
            return result
        all_ids = sr.lines[0].decode().split() if sr.lines and sr.lines[0] else []
        total = min(len(all_ids), MAX_EMAILS)
        result["detail"] = f"邮件总数: {len(all_ids)} | 最多拉取: {MAX_EMAILS}"
        result["total"] = total
    except Exception as e:
        result["status"] = "error"
        result["detail"] = f"搜索异常: {e}"
        return result

    if total == 0:
        result["status"] = "success"
        result["detail"] += " | 无邮件"
        await conn.logout()
        return result

    # Step 5: 拉取邮件头（最新 page_size 封）
    result["step"] = "fetch_headers"
    try:
        recent = all_ids[-MAX_EMAILS:] if len(all_ids) > MAX_EMAILS else all_ids
        recent.reverse()
        start = (page - 1) * page_size
        end = min(start + page_size, total)
        page_ids = recent[start:end]

        emails = []
        fetch_errors = []
        for uid in page_ids[:5]:  # 测试只取前5封
            try:
                fr = await conn.fetch(uid, '(BODY.PEEK[HEADER.FIELDS (SUBJECT FROM TO DATE)] FLAGS)')
                if fr.result == 'OK':
                    # 同时返回原始 lines 方便调试
                    parsed = _parse_header_only(fr, uid)
                    parsed["_raw_lines"] = [str(line)[:200] for line in fr.lines[:10]]
                    emails.append(parsed)
                else:
                    fetch_errors.append(f"uid={uid}: {fr.result}")
            except Exception as fe:
                fetch_errors.append(f"uid={uid}: {fe}")

        result["emails"] = emails
        result["fetch_errors"] = fetch_errors
    except Exception as e:
        result["status"] = "error"
        result["detail"] += f" | 拉取异常: {e}"
        await conn.logout()
        return result

    # Step 6: 取一封完整邮件测试解析
    result["step"] = "fetch_detail"
    try:
        test_uid = recent[0]  # 最新一封
        fr = await conn.fetch(test_uid, '(BODY.PEEK[])')
        if fr.result == 'OK':
            raw_raw = b""
            for line in fr.lines:
                if isinstance(line, (bytes, bytearray)):
                    raw_raw += bytes(line)
            literal = _extract_literal(fr.lines)
            parsed = _parse_full_email(literal)
            result["detail_sample"] = {
                "uid": test_uid,
                "subject": parsed["subject"],
                "from": parsed["from"],
                "body_preview": parsed["body_text"][:200],
                "literal_size": len(literal),
                "raw_total_size": len(raw_raw),
            }
    except Exception:
        pass

    result["status"] = "success"
    await conn.logout()
    return result


@email_router.post("/send", dependencies=[Depends(require_internal_token)])
async def send_email(data: SendEmailRequest):
    """发送邮件（JSON base64附件）"""
    creds = _load_user_email(data.recipient)
    if not creds or not creds["email_user"] or not creds["email_auth_code"]:
        return {"status": "error", "message": "未找到邮箱配置"}
    try:
        msg = MIMEMultipart()
        msg["From"] = creds["email_user"]
        msg["To"] = data.to
        msg["Subject"] = data.subject
        msg.attach(MIMEText(data.body, "plain", "utf-8"))
        for att in data.attachments:
            fname = att.get("filename", "attachment")
            content = base64.b64decode(att.get("content", ""))
            part = MIMEBase("application", "octet-stream")
            part.set_payload(content)
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", f'attachment; filename="{fname}"')
            msg.attach(part)

        def _send():
            s = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=15)
            s.login(creds["email_user"], creds["email_auth_code"])
            s.send_message(msg)
            s.quit()
        await asyncio.to_thread(_send)
        return {"status": "success", "message": "邮件已发送"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@email_router.post("/send_with_files", dependencies=[Depends(require_internal_token)])
async def send_email_with_files(
    recipient: str = Form(...),
    to: str = Form(...),
    subject: str = Form(...),
    body: str = Form(""),
    files: list[UploadFile] = File(default=[]),
):
    """发送邮件（表单上传）"""
    creds = _load_user_email(recipient)
    if not creds or not creds["email_user"] or not creds["email_auth_code"]:
        return {"status": "error", "message": "未找到邮箱配置"}
    try:
        msg = MIMEMultipart()
        msg["From"] = creds["email_user"]
        msg["To"] = to
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain", "utf-8"))
        for file in files:
            content = await file.read()
            part = MIMEBase("application", "octet-stream")
            part.set_payload(content)
            encoders.encode_base64(part)
            part.add_header("Content-Disposition",
                            f'attachment; filename="{file.filename or "attachment"}"')
            msg.attach(part)

        def _send():
            s = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=15)
            s.login(creds["email_user"], creds["email_auth_code"])
            s.send_message(msg)
            s.quit()
        await asyncio.to_thread(_send)
        return {"status": "success", "message": "邮件已发送"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@email_router.post("/reply", dependencies=[Depends(require_internal_token)])
async def reply_email(
    recipient: str = Form(...),
    uid: str = Form(...),
    body: str = Form(...),
    files: list[UploadFile] = File(default=[]),
):
    """回复指定邮件 — 带 In-Reply-To / References 头，正确串接邮件线程"""
    creds = _load_user_email(recipient)
    if not creds or not creds["email_user"] or not creds["email_auth_code"]:
        return {"status": "error", "message": "未找到邮箱配置"}

    try:
        # 1. 获取原始邮件（拿到 Message-ID、From、Subject）
        async with _with_imap(recipient) as conn:
            if not conn:
                return {"status": "error", "message": "无法连接邮箱"}
            fr = await conn.fetch(uid, '(BODY.PEEK[HEADER.FIELDS (SUBJECT FROM MESSAGE-ID REFERENCES)])')
            if fr.result != 'OK':
                return {"status": "error", "message": "获取原始邮件失败"}

            literal = _extract_literal(fr.lines).decode("utf-8", errors="replace")
            orig_subject = orig_from = orig_msgid = orig_refs = ""
            for line in literal.split('\r\n'):
                low = line.lower()
                if low.startswith('subject:'):
                    orig_subject = _decode_hdr(line[8:].strip())
                elif low.startswith('from:'):
                    orig_from = _decode_hdr(line[5:].strip())
                elif low.startswith('message-id:'):
                    orig_msgid = line[11:].strip()
                elif low.startswith('references:'):
                    orig_refs = line[11:].strip()

        if not orig_from:
            return {"status": "error", "message": "无法解析原始发件人"}

        # 2. 构建回复邮件
        reply_subject = orig_subject
        if reply_subject and not reply_subject.lower().startswith('re:'):
            reply_subject = 'Re: ' + reply_subject

        msg = MIMEMultipart()
        msg["From"] = creds["email_user"]
        msg["To"] = orig_from
        msg["Subject"] = reply_subject
        if orig_msgid:
            msg["In-Reply-To"] = orig_msgid
            # References: 原始 References + 原始 Message-ID
            refs = (orig_refs + ' ' if orig_refs else '') + orig_msgid
            msg["References"] = refs

        msg.attach(MIMEText(body, "plain", "utf-8"))
        for file in files:
            content = await file.read()
            part = MIMEBase("application", "octet-stream")
            part.set_payload(content)
            encoders.encode_base64(part)
            part.add_header("Content-Disposition",
                            f'attachment; filename="{file.filename or "attachment"}"')
            msg.attach(part)

        def _send():
            s = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=15)
            s.login(creds["email_user"], creds["email_auth_code"])
            s.send_message(msg)
            s.quit()
        await asyncio.to_thread(_send)
        return {"status": "success", "message": f"已回复 {orig_from}"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@email_router.get("/start_monitor")
async def api_start_monitor(recipient: str = Query(...)):
    start_email_monitor(recipient)
    return {"status": "ok"}


@email_router.get("/stop_monitor")
async def api_stop_monitor(recipient: str = Query(...)):
    stop_email_monitor(recipient)
    return {"status": "ok"}


@email_router.get("/monitor_status")
async def api_monitor_status(recipient: str = Query(...)):
    t = _monitor_tasks.get(recipient)
    return {"recipient": recipient, "monitoring": t is not None and not t.done()}


@email_router.get("/unread_count")
async def api_unread_count(recipient: str = Query(...)):
    """快速查询未读邮件数量（用于前端 badge 初始化）"""
    try:
        async with _with_imap(recipient) as conn:
            if not conn:
                return {"status": "error", "count": 0}
            sr = await conn.search('UNSEEN')
            if sr.result == 'OK' and sr.lines and sr.lines[0]:
                uids = sr.lines[0].decode().split()
                return {"status": "success", "count": len(uids)}
            return {"status": "success", "count": 0}
    except Exception:
        return {"status": "error", "count": 0}


@email_router.get("/config")
async def api_config(recipient: str = Query(...)):
    creds = _load_user_email(recipient)
    if not creds:
        return {"status": "error"}
    return {
        "status": "success",
        "email_user": creds["email_user"],
        "has_auth_code": bool(creds.get("email_auth_code")),
    }
