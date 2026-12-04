"""Phase 25 · 会话历史查询（从 client_data 抽出）。"""
from aiomysql import Error


async def pull_chat_history(conversation_id: str):
    try:
        from repositories.messaging.message_history_repository import MessageHistoryRepository
        return await MessageHistoryRepository().get_archive_history(conversation_id)
    except Error as e:
        print(f"查询数据库错误: {e}")
        return None
