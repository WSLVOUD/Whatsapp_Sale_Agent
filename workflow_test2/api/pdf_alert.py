"""客户发来 PDF / 文档时，自动给业务员留一条 AI 提醒

背景：
    客户把询盘、图纸、竞品报价以 PDF 发过来时，AI 只是把文件存进库里，
    CRM 的「AI 提醒」什么都不出现 —— 业务员很容易漏看。
    业务要求：客户发 PDF = 需要人看，必须提醒。

做法（后台轮询，不动 n8n）：
    每 60 秒扫一遍 conversations 里最近 30 分钟、内容含 "[sent a pdf]" 的客户消息，
    同一个客户同一个时间点只提醒一次。
"""

import asyncio
import os

from dbmysql.caozuo import get_db_connection
from config.settings import load_settings

_P = load_settings().pdf_alert
CHECK_SECONDS = _P.check_seconds
LOOKBACK_MINUTES = _P.lookback_minutes

_task = None


async def _scan_once():
    try:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                # 最近半小时客户发来的 pdf 占位消息（n8n 写的是 "[sent a pdf] parsing in progress"）
                await cur.execute(
                    "SELECT phone_number, recipient, MAX(time) t FROM conversations "
                    "WHERE role='user' AND chat LIKE %s "
                    "AND time >= NOW() - INTERVAL %s MINUTE "
                    "GROUP BY phone_number, recipient",
                    ("%[sent a pdf]%", LOOKBACK_MINUTES))
                rows = await cur.fetchall()
                pending = [(r[0], r[1], r[2]) for r in rows]
    except Exception as e:
        print(f"[PDF提醒] 扫描失败（忽略）: {e}")
        return

    for phone, recipient, msg_time in pending:
        try:
            async with get_db_connection() as conn:
                async with conn.cursor() as cur:
                    # 这条 PDF 之后已经有提醒 → 不重复插
                    await cur.execute(
                        "SELECT 1 FROM ai_alert WHERE phone_number=%s "
                        "AND created_at >= %s LIMIT 1", (phone, msg_time))
                    if await cur.fetchone():
                        continue

            from agents_tools.sale_tool import notify_human
            await notify_human(
                phone=phone,
                recipient=recipient or "",
                reason="客户发来 PDF 文件，请查看",
                question="客户发来一个 PDF 文件，请打开看看内容并跟进。",
            )
            print(f"[PDF提醒] {phone} 客户发来 PDF，已生成 AI 提醒")
        except Exception as e:
            print(f"[PDF提醒] {phone} 创建提醒失败（忽略）: {e}")


async def _loop():
    await asyncio.sleep(20)
    while True:
        try:
            await _scan_once()
        except Exception as e:
            print(f"[PDF提醒] 本轮失败（忽略）: {type(e).__name__}: {e}")
        await asyncio.sleep(max(30, CHECK_SECONDS))


def start():
    global _task
    if not _P.enabled:
        print("[PDF提醒] 已关闭")
        return
    if _task and not _task.done():
        return
    _task = asyncio.create_task(_loop())
    print(f"[PDF提醒] 已启动：每 {CHECK_SECONDS} 秒检查一次客户发来的 PDF")
