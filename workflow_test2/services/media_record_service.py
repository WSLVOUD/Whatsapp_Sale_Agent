"""人工媒体发送后的数据库记录（Phase 6 · Batch 4）。

从 `api/follow_system.py` 抽离的媒体记录逻辑：
- 立即写一条带文件名的 chat_history_archive / conversations；
- 等 UltraMsg 回调后补真实文件名（重试 30 次）；
- 提供文件名查询/修改。

SQL 全部在 `dbmysql.repositories.agent_repository`。
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta


class MediaRecordService:
    async def _resolve_recipient(self, phone: str) -> str:
        from services.customer_owner_service import CustomerOwnerService
        return await CustomerOwnerService().primary_recipient(phone)

    async def insert_sent_file_row(self, to: str, media_url: str, filename: str,
                                   msg_id: str = "", recipient: str = "") -> None:
        from dbmysql.repositories import agent_repository as repo
        try:
            if not media_url:
                return
            if not recipient:
                recipient = await self._resolve_recipient(to)
            if not recipient:
                print(f"[file-db] {to} 查不到归属业务员，先按空写")
            to = str(to or "")[:35]
            recipient = str(recipient or "")[:15]
            filename = str(filename or "")[:255]
            msg_id = str(msg_id or "")[:191]
            conv_id = f"{to}+{recipient}"[:50]

            row = await repo.find_archive_by_url(to, media_url)
            if row:
                await repo.update_archive_filename(to, recipient, media_url, filename)
                print(f"[file-db] 已存在的行补上文件名: {to} | {filename}")
                return
            await repo.insert_archive_media(conv_id, to, recipient, media_url,
                                            msg_id, "", filename)
            await repo.insert_conversation_media(to, "ai: " + media_url, recipient,
                                                 "", "")
            print(f"[file-db] 已写入文件记录: {to} | {filename} | {media_url}")
        except Exception as e:
            print(f"[file-db] 写文件记录失败: {type(e).__name__}: {e}")

    async def save_sent_file_to_db(self, to: str, media_url: str, filename: str,
                                   sender_name: str = "", msg_id: str = "") -> None:
        from dbmysql.repositories import agent_repository as repo
        started = datetime.now() - timedelta(seconds=30)
        try:
            recipient = await self._resolve_recipient(to)
            if not recipient:
                print(f"[file-db] 缺少业务账号，停止写入未隔离的会话: {to}")
                return
            to = str(to or "")[:35]
            recipient = str(recipient or "")[:15]
            filename = str(filename or "")[:255]
            msg_id = str(msg_id or "")[:191]
            conv_id = f"{to}+{recipient}"[:50]

            for attempt in range(1, 31):
                chat_url = ""
                try:
                    if msg_id:
                        chat_url = await repo.find_archive_by_msgid(msg_id, recipient)
                    if not chat_url and media_url:
                        chat_url = await repo.find_archive_by_chat(media_url, recipient)
                    if not chat_url:
                        chat_url = await repo.find_latest_unnamed_media(
                            to, recipient, started)
                    if chat_url:
                        n_archive = await repo.update_archive_filename(
                            to, recipient, chat_url, filename or "")
                        n_conv = await repo.update_conversation_filename(
                            to, recipient, chat_url, filename or "")
                        if n_archive or n_conv:
                            print(f"[file-db] 第 {attempt} 次补成功: {to} | {filename} "
                                  f"| archive={n_archive} conversations={n_conv}")
                            try:
                                from services.websocket_manager import manager
                                await manager.broadcast_to_recipient(recipient, {
                                    "type": "media_name",
                                    "phone": to,
                                    "chat": chat_url,
                                    "filename": filename or "",
                                })
                            except Exception as _we:
                                print(f"[file-db] 推送文件名失败（忽略）: {_we}")
                            return
                except Exception as e:
                    print(f"[file-db] 第 {attempt} 次尝试异常: {e}")
                if attempt == 1:
                    print(f"[file-db] 还没看到回调记录，开始每 2 秒重试（最多 30 次）: "
                          f"{to} | {filename}")
                await asyncio.sleep(2)

            if media_url:
                try:
                    await repo.insert_conversation_media(to, media_url, recipient,
                                                         sender_name or "",
                                                         filename or "")
                    await repo.insert_archive_media(conv_id, to, recipient, media_url,
                                                    "", sender_name or "", filename or "")
                    print(f"[file-db] 等不到回调，自己插了一条: {to} | {filename}")
                except Exception as e3:
                    print(f"[file-db] 新插失败: {e3}")
            else:
                print(f"[file-db] 等不到回调，且拿不到 url，放弃: {to} | {filename}")
        except Exception as e:
            print(f"[file-db] 总体失败（不影响发送）: {e}")

    async def get_filename(self, phone: str, media_url: str) -> str:
        from dbmysql.repositories import agent_repository as repo
        return await repo.archive_filename(phone, media_url)

    async def set_filename(self, phone: str, media_url: str, filename: str) -> bool:
        from dbmysql.repositories import agent_repository as repo
        return await repo.set_archive_filename(phone, media_url, filename)

    async def get_filename_by_url(self, url: str) -> str:
        from dbmysql.repositories import agent_repository as repo
        return await repo.filename_by_url(url)

    async def set_filename_by_url(self, url: str, filename: str) -> int:
        from dbmysql.repositories import agent_repository as repo
        return await repo.set_filename_by_url(url, filename)
