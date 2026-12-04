"""消息域 Repository（Phase 1 迁移中）。

已迁移（B1 只读）：
- get_dbchat_history

Phase 13 · Batch 1：insert_email_record 改走 6001 内部 API。
未迁移：案例视频任务（B4），不改消息生命周期与 Outbox。
"""
from typing import Optional

import aiomysql
from aiomysql import Error

from dbmysql.repositories.base_repository import db
from dbmysql.unit_of_work import UnitOfWork

# Phase 15.7：默认使用进程级共享 CrmClient（测试仍可覆盖本模块变量）。
_EMAIL_CRM_CLIENT = None


def _get_crm_client():
    global _EMAIL_CRM_CLIENT
    if _EMAIL_CRM_CLIENT is None:
        from clients.crm_client import get_shared_crm_client
        _EMAIL_CRM_CLIENT = get_shared_crm_client()
    return _EMAIL_CRM_CLIENT


async def get_dbchat_history(
    userID: str,
    recipient: str,
    limit: Optional[int] = 30,
    time: bool = False,
):
    """获取指定客户的最近会话历史（SQL 与返回结构保持原样）。"""
    try:
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                query = """
    SELECT chat, time FROM (
        SELECT id, chat, time FROM conversations 
        WHERE phone_number = %s AND recipient = %s
        ORDER BY time DESC, id DESC
        LIMIT %s
    ) AS recent_chats
    ORDER BY id ASC;
                """
                await cursor.execute(query, (userID, recipient, limit))
                rows = await cursor.fetchall()
                final_time = rows[-1]['time'] if rows else None

        if time:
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
        else:
            chat_list = [item.get("chat", "") for item in rows if item.get("chat")]
            chat_history = '\n'.join(chat_list)

        return {"status": "success", "user": userID,
                "data": chat_history, "time": final_time}
    except Error as e:
        return {"status": "error", "message": f"查询错误: {str(e)}"}


def _new_uow() -> UnitOfWork:
    """本次事务边界（Phase 34.9），复用仓库既有的 `db()` 连接提供者。"""
    return UnitOfWork(db)


async def get_case_video_rows(phone: str):
    """返回这个客户所有案例视频任务记录 [{'video_type':..., 'state':...}]"""
    try:
        p = phone if phone.endswith('@c.us') else phone + '@c.us'
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT video_type, state, source FROM case_video_task WHERE phone_number = %s",
                    (p,)
                )
                return await cursor.fetchall() or []
    except Exception as e:
        print(f"查询案例视频任务失败: {e}")
        return []

async def create_case_video_task(phone: str, video_type: str, source: str = 'system',
                                 state: str = 'pending', uow_factory=None):
    """创建任务；已存在（唯一键冲突）返回 False"""
    try:
        p = phone if phone.endswith('@c.us') else phone + '@c.us'
        vt = str(video_type or '-').strip()[:10]
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor(aiomysql.DictCursor) as cursor:
                try:
                    await cursor.execute(
                        "INSERT INTO case_video_task (phone_number, video_type, state, source) VALUES (%s, %s, %s, %s)",
                        (p, vt, state, source)
                    )
                    await uow.commit()
                    print(f"[案例视频] 建任务: {p} / {vt} / {state} / source={source}")
                    return True
                except Exception:
                    # 异常退出时 UnitOfWork 自动回滚（唯一键冲突 → False）
                    return False
    except Exception as e:
        print(f"创建案例视频任务失败: {e}")
        return False

async def mark_case_video_state(phone: str, video_type: str, state: str,
                                uow_factory=None):
    """更新任务状态：sent / failed"""
    try:
        p = phone if phone.endswith('@c.us') else phone + '@c.us'
        vt = str(video_type or '-').strip()[:10]
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "UPDATE case_video_task SET state = %s WHERE phone_number = %s AND video_type = %s",
                    (state, p, vt)
                )
            await uow.commit()
        print(f"[案例视频] 状态 -> {state}: {p} / {vt}")
        return True
    except Exception as e:
        print(f"更新案例视频任务状态失败: {e}")
        return False

async def insert_email_record(phone_number: str, recipient: str = None):
    """
    插入邮件发送记录到email_manage表
    如果手机号已存在（唯一键冲突），视为成功，返回True
    其他异常返回False

    Phase 13 · Batch 1：经 6001 `POST /internal/crm/email_manage_record`。
    1062 唯一键冲突在 6001 侧同样视为成功；失败返回 False，不向上抛。
    """
    try:
        result = await _get_crm_client().insert_email_record(phone_number, recipient)
        if not isinstance(result, dict):
            print(f"[crm-write] email_manage_record 响应非法: {phone_number}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] email_manage_record 被拒绝: {phone_number} "
                  f"reason={result.get('reason')}")
            return False
        return True

    except Exception as e:
        print(f"插入邮件记录失败: {e}")
        return False
