"""
邮箱模块 —— 发送箱 / 收件箱 / 邮件内容 / 附件下载
"""
import os as _os
import base64
from email import policy
from email.parser import BytesParser
from email.header import decode_header
from typing import Optional

from fastapi import APIRouter, Query, Depends, HTTPException
from fastapi.responses import Response

from api.auth import get_current_user, UserInfo
from common_func.client_data import get_db_connection
import aiomysql

def _is_admin(user: UserInfo) -> bool:
    return user.role == "admin"

email_router = APIRouter(prefix="/api/email", tags=["邮箱"])


# ==================== 邮件列表 ====================

@email_router.get("/sent")
async def list_sent_mails(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    subject: Optional[str] = Query(None, description="按主题模糊搜索"),
    account: Optional[str] = Query(None, description="管理员专用：指定查看某人邮箱"),
    current_user: UserInfo = Depends(get_current_user),
):
    """分页查询发送箱，管理员可查看全部并筛选"""
    user_email = current_user.username
    base_sql = "SELECT id, uid, subject, sender, send_date, recipient_list, file_path FROM sent_mails"
    count_sql = "SELECT COUNT(*) as total FROM sent_mails"
    conditions = []
    params = []

    if _is_admin(current_user) and account:
        conditions.append("(sender = %s OR sender LIKE %s)")
        params.extend([account, f"{account}%"])
    elif not _is_admin(current_user):
        conditions.append("(sender = %s OR sender LIKE %s)")
        params.extend([user_email, f"{user_email}%"])

    if subject:
        conditions.append("subject LIKE %s")
        params.append(f"%{subject}%")

    where = " WHERE " + " AND ".join(conditions) if conditions else ""

    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(count_sql + where, params)
            row = await cur.fetchone()
            total = row["total"] if row else 0

            list_sql = base_sql + where + " ORDER BY send_date DESC LIMIT %s OFFSET %s"
            offset = (page - 1) * page_size
            await cur.execute(list_sql, params + [page_size, offset])
            rows = await cur.fetchall()

            # 处理日期序列化
            for r in rows:
                for k, v in r.items():
                    if hasattr(v, 'isoformat'):
                        r[k] = v.isoformat()

            total_pages = (total + page_size - 1) // page_size if total > 0 else 0
            return {
                "code": 200, "message": "success",
                "data": {
                    "list": rows,
                    "pagination": {"page": page, "page_size": page_size, "total": total,
                                   "total_pages": total_pages,
                                   "has_next": page < total_pages, "has_prev": page > 1},
                },
            }


@email_router.get("/received")
async def list_received_mails(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    subject: Optional[str] = Query(None, description="按主题模糊搜索"),
    account: Optional[str] = Query(None, description="管理员专用：指定查看某人邮箱"),
    current_user: UserInfo = Depends(get_current_user),
):
    """分页查询收件箱，管理员可查看全部并筛选"""
    user_email = current_user.username
    base_sql = "SELECT id, uid, subject, sender, send_date, recipient_list, file_path, account_email FROM received_mails"
    count_sql = "SELECT COUNT(*) as total FROM received_mails"
    conditions = []
    params = []

    if _is_admin(current_user) and account:
        conditions.append("(account_email = %s OR account_email LIKE %s)")
        params.extend([account, f"{account}%"])
    elif not _is_admin(current_user):
        conditions.append("(account_email = %s OR account_email LIKE %s)")
        params.extend([user_email, f"{user_email}%"])

    if subject:
        conditions.append("subject LIKE %s")
        params.append(f"%{subject}%")

    where = " WHERE " + " AND ".join(conditions) if conditions else ""

    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(count_sql + where, params)
            row = await cur.fetchone()
            total = row["total"] if row else 0

            list_sql = base_sql + where + " ORDER BY send_date DESC LIMIT %s OFFSET %s"
            offset = (page - 1) * page_size
            await cur.execute(list_sql, params + [page_size, offset])
            rows = await cur.fetchall()

            for r in rows:
                for k, v in r.items():
                    if hasattr(v, 'isoformat'):
                        r[k] = v.isoformat()

            total_pages = (total + page_size - 1) // page_size if total > 0 else 0
            return {
                "code": 200, "message": "success",
                "data": {
                    "list": rows,
                    "pagination": {"page": page, "page_size": page_size, "total": total,
                                   "total_pages": total_pages,
                                   "has_next": page < total_pages, "has_prev": page > 1},
                },
            }


# ==================== 账号列表（管理员筛选用） ====================

@email_router.get("/accounts")
async def list_email_accounts(current_user: UserInfo = Depends(get_current_user)):
    """获取所有邮箱账号列表，管理员用于筛选"""
    if not _is_admin(current_user):
        return {"code": 200, "data": {"accounts": []}}

    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute("SELECT DISTINCT sender FROM sent_mails UNION SELECT DISTINCT account_email FROM received_mails")
            rows = await cur.fetchall()
            accounts = sorted(set(
                r["sender"] for r in rows if r["sender"]
            ))
            return {"code": 200, "data": {"accounts": accounts}}


# ==================== 邮件内容 ====================

@email_router.get("/content")
async def get_email_content(file_path: str = Query(..., description=".eml 文件绝对路径")):
    """读取并解析 .eml 文件"""
    try:
        if not file_path:
            raise HTTPException(status_code=400, detail="file_path 不能为空")

        real_path = _os.path.realpath(file_path)
        if not (real_path.startswith("/data/mails/") or real_path.startswith("/data/received_mails/")):
            raise HTTPException(status_code=403, detail="无权访问该路径")
        if not _os.path.isfile(real_path):
            raise HTTPException(status_code=404, detail=f"邮件文件不存在: {file_path}")

        with open(real_path, "rb") as f:
            msg = BytesParser(policy=policy.default).parse(f)

        subject = ""
        if msg["subject"]:
            decoded = decode_header(msg["subject"])
            subject = "".join(
                part.decode(c or "utf-8") if isinstance(part, bytes) else str(part)
                for part, c in decoded
            )

        body_text = ""
        body_html = ""
        inline_images: dict[str, str] = {}

        if msg.is_multipart():
            for part in msg.walk():
                ct = part.get_content_type()
                if ct == "text/plain" and not body_text:
                    try:
                        body_text = part.get_content()
                    except Exception:
                        pass
                elif ct == "text/html" and not body_html:
                    try:
                        body_html = part.get_content()
                    except Exception:
                        pass
                cid = str(part.get("Content-ID", "")).strip("<>")
                if cid and ct.startswith("image/"):
                    payload = part.get_payload(decode=True)
                    if payload:
                        b64 = base64.b64encode(payload).decode("ascii")
                        inline_images[cid] = f"data:{ct};base64,{b64}"
        else:
            ct = msg.get_content_type()
            try:
                if ct == "text/html":
                    body_html = msg.get_content()
                else:
                    body_text = msg.get_content()
            except Exception:
                pass

        if body_html and inline_images:
            for cid, uri in inline_images.items():
                body_html = body_html.replace(f"cid:{cid}", uri)

        attachments: list[dict] = []
        idx = 0
        for part in msg.walk():
            if "attachment" in str(part.get("Content-Disposition", "")):
                fn = part.get_filename() or f"attachment_{idx}"
                decoded = decode_header(fn)
                fn_decoded = "".join(
                    p.decode(c or "utf-8") if isinstance(p, bytes) else str(p)
                    for p, c in decoded
                )
                attachments.append({
                    "index": idx,
                    "filename": fn_decoded,
                    "content_type": part.get_content_type(),
                    "size": len(part.get_payload(decode=True) or b""),
                })
                idx += 1

        return {
            "code": 200,
            "data": {
                "subject": subject,
                "from": msg["from"] or "",
                "to": msg["to"] or "",
                "date": msg["date"] or "",
                "body_text": body_text,
                "body_html": body_html,
                "attachments": attachments,
            },
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"解析邮件失败: {str(e)}")


# ==================== 附件下载 ====================

@email_router.get("/attachment")
async def download_attachment(
    file_path: str = Query(..., description=".eml 文件路径"),
    index: int = Query(0, ge=0, description="附件序号"),
):
    """下载邮件中的附件"""
    try:
        real_path = _os.path.realpath(file_path)
        if not (real_path.startswith("/data/mails/") or real_path.startswith("/data/received_mails/")):
            raise HTTPException(status_code=403, detail="无权访问该路径")
        if not _os.path.isfile(real_path):
            raise HTTPException(status_code=404, detail="邮件文件不存在")

        with open(real_path, "rb") as f:
            msg = BytesParser(policy=policy.default).parse(f)

        attach_idx = 0
        for part in msg.walk():
            if "attachment" in str(part.get("Content-Disposition", "")):
                if attach_idx == index:
                    payload = part.get_payload(decode=True)
                    if not payload:
                        raise HTTPException(status_code=500, detail="附件内容为空")
                    fn = part.get_filename() or f"attachment_{index}"
                    try:
                        dn = decode_header(fn)
                        fn = "".join(p.decode(c or "utf-8") if isinstance(p, bytes) else str(p) for p, c in dn)
                    except Exception:
                        pass
                    from urllib.parse import quote
                    return Response(
                        content=payload,
                        media_type=part.get_content_type() or "application/octet-stream",
                        headers={
                            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(fn, safe='')}",
                            "Content-Length": str(len(payload)),
                        },
                    )
                attach_idx += 1

        raise HTTPException(status_code=404, detail=f"附件 index={index} 不存在")

    except HTTPException:
        raise
    except Exception as e:
        print(f"[attachment] error={type(e).__name__}")
        raise HTTPException(status_code=500, detail=f"获取附件失败: {str(e)}")
