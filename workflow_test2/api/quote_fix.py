"""补全「引用」信息：客户引用的如果是文件/图片，CRM 现在什么都不显示

问题根因：
    WhatsApp 的引用消息里，被引用的文件正文是空的（body=""），只有 id。
    n8n 只把 quotedMsg.body 写进库 → 库里 quoted_text 是 NULL → CRM 引用块空白。

做法（后台轮询，不改 n8n）：
    ① 找最近 N 分钟里 role='user' 且 quoted_text 为空的客户消息
    ② 用 UltraMsg /chats/messages 拉这个会话，按 msgid 找到 quotedMsg.id
    ③ 用这个 id 去 chat_history_archive 找到被引用的那条
       · 是文件 → 写 "📄 文件名"
       · 是文字 → 写正文
    ④ 回填 quoted_sender / quoted_text，CRM 立刻能显示引用块
"""

import asyncio
import os
from datetime import datetime

from dbmysql.caozuo import get_db_connection
from dbmysql.unit_of_work import UnitOfWork
from config.settings import load_settings

_Q = load_settings().quote_fix
CHECK_SECONDS = _Q.check_seconds
LOOKBACK_MINUTES = _Q.lookback_minutes
LIMIT_CHATS = _Q.max_chats

_task = None


def _accounts(recipient: str):
    try:
        from agents_tools.sale_tool import CASE_VIDEO_ACCOUNTS
        acc = CASE_VIDEO_ACCOUNTS.get(recipient or "")
        if acc:
            return acc.get("instance_id", ""), acc.get("ultramsg_token", "")
    except Exception:
        pass
    return "", ""


def _fetch_msgs(instance: str, token: str, phone: str, limit: int = 20):
    try:
        from integrations.ultramsg_client import fetch_chat_messages
        return fetch_chat_messages(instance, token, phone, limit)
    except Exception as e:
        print(f"[引用补全] 拉消息失败 {phone}: {type(e).__name__}: {str(e)[:60]}")
        return []


async def _quoted_ref(cur, quoted_id: str, recipient: str, qtype: str = "",
                      quote_time=None):
    """用被引用消息的 id 找到本地那条，拼出可显示的文字

    本地查不到时（我们自己发的文件，库里可能没存 msgid）：
        · 知道类型就按类型显示（[文件] / [图片] / [视频]）
        · 是文件再往前找最近一条我们发过的文件，用它的文件名（大概率就是它）
    """
    await cur.execute(
        "SELECT chat, filename, role FROM chat_history_archive WHERE msgid=%s LIMIT 1",
        (quoted_id,))
    row = await cur.fetchone()
    if row:
        chat, filename, role = row[0], row[1], row[2]
        if filename:
            return role or "", f"[文件] {filename}"
        text = str(chat or "").strip()
        if text.startswith("http://") or text.startswith("https://"):
            return role or "", "[文件]（链接）"
        return role or "", text[:300]

    # 本地没有 → 按类型给个可读的占位
    kind = {"document": "[文件]", "image": "[图片]", "video": "[视频]",
            "ptt": "[语音]", "audio": "[语音]"}.get((qtype or "").lower())
    if kind == "[文件]" and quote_time:
        try:
            await cur.execute(
                "SELECT filename FROM chat_history_archive WHERE role<>'user' "
                "AND filename IS NOT NULL AND filename<>'' AND message_time<=%s "
                "ORDER BY message_time DESC LIMIT 1", (quote_time,))
            r2 = await cur.fetchone()
            if r2 and r2[0]:
                return "", f"[文件] {r2[0]}"
        except Exception:
            pass
    if kind:
        return "", kind
    return None, None


async def _scan_once(uow_factory=None):
    # 默认工厂使用本模块的 get_db_connection 符号，保持既有测试注入点可用。
    def _new_uow():
        return UnitOfWork(get_db_connection)

    try:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT DISTINCT phone_number, recipient FROM chat_history_archive "
                    "WHERE message_time >= NOW() - INTERVAL %s MINUTE "
                    "AND role='user' AND (quoted_text IS NULL OR quoted_text='') "
                    "LIMIT %s", (LOOKBACK_MINUTES, LIMIT_CHATS))
                targets = await cur.fetchall()
    except Exception as e:
        print(f"[引用补全] 取待处理会话失败: {e}")
        return

    fixed = 0
    for phone, recipient in targets:
        instance, token = _accounts(recipient)
        if not instance:
            continue
        msgs = await asyncio.to_thread(_fetch_msgs, instance, token, phone)
        if not msgs:
            continue
        by_id = {}
        type_by_id = {}
        for m in msgs:
            mid = str(m.get("id") or "")
            if mid:
                type_by_id[mid] = str(m.get("type") or "")
            q = m.get("quotedMsg") or {}
            qid = str(q.get("id") or "") if isinstance(q, dict) else ""
            qbody = (q.get("body") or "") if isinstance(q, dict) else ""
            if mid and qid and not qbody:
                by_id[mid] = qid
        if not by_id:
            continue

        try:
            # Phase 34.9：一个会话的引用回填 = 一个事务；成功提交一次，异常回滚。
            async with (uow_factory or _new_uow)() as uow:
                async with uow.cursor() as cur:
                    for mid, qid in by_id.items():
                        await cur.execute(
                            "SELECT id, message_time FROM chat_history_archive WHERE msgid=%s "
                            "AND (quoted_text IS NULL OR quoted_text='') LIMIT 1", (mid,))
                        row = await cur.fetchone()
                        if not row:
                            continue
                        sender, text = await _quoted_ref(
                            cur, qid, recipient,
                            qtype=type_by_id.get(qid, ""), quote_time=row[1])
                        if not text:
                            continue
                        await cur.execute(
                            "UPDATE chat_history_archive SET quoted_sender=%s, quoted_text=%s "
                            "WHERE id=%s", (sender, text, row[0]))
                        fixed += 1
                await uow.commit()
        except Exception as e:
            print(f"[引用补全] 写库失败 {phone}: {e}")

    if fixed:
        print(f"[引用补全] 本轮补了 {fixed} 条引用")


async def _loop():
    await asyncio.sleep(30)
    while True:
        try:
            await _scan_once()
        except Exception as e:
            print(f"[引用补全] 本轮失败（忽略）: {type(e).__name__}: {e}")
        await asyncio.sleep(max(30, CHECK_SECONDS))


def start():
    global _task
    if not _Q.enabled:
        print("[引用补全] 已关闭")
        return
    if _task and not _task.done():
        return
    _task = asyncio.create_task(_loop())
    print(f"[引用补全] 已启动：每 {CHECK_SECONDS} 秒补一次被引用的文件/图片")
