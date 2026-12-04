"""Phase 25 · 文档/媒体出站记录（从 sale_tool 抽出）。"""
import asyncio
import json
from time import time

import aiomysql

_name_fill_tasks = set()


def _body_id(body: str) -> str:
    try:
        return str(json.loads(body).get("id") or "")
    except Exception:
        return ""


async def _fill_sent_doc_filename(phone: str, filename: str, recipient: str,
                                  msg_id: str = "", max_wait: float = 40.0,
                                  uow_factory=None) -> None:
    from datetime import datetime, timedelta
    from dbmysql.caozuo import get_db_connection
    from dbmysql.unit_of_work import UnitOfWork

    def _new_uow():
        return UnitOfWork(get_db_connection)

    if not recipient:
        print(f"[文件名] 缺少业务账号，停止写入未隔离的会话: {phone}")
        return
    started = datetime.now() - timedelta(seconds=30)
    deadline = time() + max(max_wait, 0)
    attempt = 0

    while True:
        attempt += 1
        url = ""
        try:
            # Phase 34.9：一次补写尝试 = 一个事务；archive 与 conversations 同提交。
            async with (uow_factory or _new_uow)() as uow:
                async with uow.cursor(aiomysql.DictCursor) as cur:
                    if msg_id:
                        await cur.execute(
                            "SELECT chat FROM chat_history_archive "
                            "WHERE msgid=%s AND recipient=%s LIMIT 1",
                            (msg_id, recipient))
                        url = (await cur.fetchone() or {}).get("chat") or ""
                    if not url:
                        await cur.execute(
                            "SELECT chat FROM chat_history_archive "
                            "WHERE phone_number=%s AND (filename IS NULL OR filename='') "
                            "  AND chat LIKE 'http%%' AND role <> 'user' "
                            "  AND SUBSTRING_INDEX(chat,'/',-1) NOT LIKE '%%.%%' "
                            "  AND recipient=%s AND message_time >= %s "
                            "ORDER BY id DESC LIMIT 1", (phone, recipient, started))
                        url = (await cur.fetchone() or {}).get("chat") or ""

                    url = (url or "").strip().split("\n")[0].strip()
                    if url:
                        from dbmysql.repositories.media_record_repository import (
                            fill_archive_filename, fill_conversation_filename)
                        n_archive = await fill_archive_filename(
                            cur, filename, phone, recipient, url)
                        n_conv = await fill_conversation_filename(
                            cur, filename, phone, recipient, url)
                        await uow.commit()
                        if n_archive or n_conv:
                            print(f"[文件名] 已补: {phone} | {filename} "
                                  f"| archive={n_archive} conversations={n_conv}")
                            return
        except Exception as e:
            print(f"[文件名] 第 {attempt} 次补写失败（忽略）: {e}")

        if time() >= deadline:
            print(f"[文件名] 等不到回调记录，放弃: {phone} | {filename}")
            return
        await asyncio.sleep(2)


def _schedule_fill_filename(phone: str, filename: str, recipient: str,
                            msg_id: str = "") -> None:
    try:
        task = asyncio.create_task(
            _fill_sent_doc_filename(phone, filename, recipient, msg_id))
        _name_fill_tasks.add(task)
        task.add_done_callback(_name_fill_tasks.discard)
    except Exception as e:
        print(f"[文件名] 后台任务创建失败（忽略）: {e}")


async def _record_outbound_media(phone: str, media_url: str, filename: str,
                                 recipient: str, uow_factory=None,
                                 client_id: str = "") -> None:
    if not phone or not media_url:
        return
    try:
        from datetime import datetime
        from dbmysql.caozuo import get_db_connection
        from dbmysql.unit_of_work import UnitOfWork

        def _new_uow():
            return UnitOfWork(get_db_connection)

        url = media_url.split("?")[0]
        name = filename or url.rsplit("/", 1)[-1]
        if not recipient:
            print(f"[媒体记录] 缺少业务账号，停止写入未隔离的会话: {phone}")
            return
        phone = str(phone or "")[:35]
        recipient = str(recipient or "")[:15]
        url = str(url or "")[:2000]
        name = str(name or "")[:255]
        conv_id = f"{phone}+{recipient}"[:50]

        # Phase 34.9：存在性检查 + 两张表插入在同一事务，只提交一次。
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor() as cur:
                await cur.execute(
                    "SELECT id FROM chat_history_archive "
                    "WHERE phone_number=%s AND recipient=%s AND chat=%s LIMIT 1",
                    (phone, recipient, url))
                if await cur.fetchone():
                    # 行已存在（例如旧版先落了回显/无文件名记录）：
                    # 补上 filename 和 client_id，不要因为「已有行」就丢掉这次发送的元数据，
                    # 否则 UltraMsg 的下一条回显仍会被当成新消息。
                    from dbmysql.repositories.media_record_repository import (
                        fill_archive_client_id, fill_archive_filename,
                        fill_conversation_filename)
                    await fill_archive_filename(cur, name, phone, recipient, url)
                    await fill_archive_client_id(cur, (client_id or "")[:64],
                                                 phone, recipient, url)
                    await fill_conversation_filename(cur, name, phone, recipient, url)
                    await uow.commit()
                    return
                from dbmysql.repositories.media_record_repository import (
                    insert_conversation_media, insert_archive_media)
                await insert_conversation_media(cur, phone, url, recipient, name)
                await insert_archive_media(cur, conv_id, phone, recipient, url, name,
                                           client_id=(client_id or "")[:64])
                await uow.commit()
        print(f"[媒体记录] 已补出站记录: {phone} <- {name}")

        try:
            from services.websocket_manager import manager
            if recipient:
                await manager.broadcast_to_recipient(recipient, {
                    "type": "new_message",
                    "phone": phone,
                    "role": "ai",
                    "chat": url,
                    "time": datetime.now().isoformat(),
                    "msg_id": "",
                    # 发送方稳定身份：前端据此把这条与回显/历史拉取精确合并
                    "client_id": (client_id or "")[:64],
                    "filename": name,
                })
        except Exception as we:
            print(f"[媒体记录] 推送失败（忽略）: {we}")
    except Exception as e:
        print(f"[媒体记录] 写入失败（忽略）: {e}")
