"""Phase 25 · 对话历史格式化（从 client_data 抽出）。"""
from common_func.client_data_utils import timestamp_to_datetime as _timestamp_to_datetime_impl


def timestamp_to_datetime(timestamp, target_timezone=8):
    return _timestamp_to_datetime_impl(timestamp, target_timezone)


async def dbchat_history(userID: str, limit: int = 30, time: bool = False):
    try:
        from repositories.messaging.message_history_repository import MessageHistoryRepository
        rows = await MessageHistoryRepository().get_recent_chats(userID, limit)

        if time:
            chat_list = []
            for item in rows:
                if item.get("chat"):
                    chat_time = item.get("time")
                    if chat_time:
                        if hasattr(chat_time, "strftime"):
                            time_str = chat_time.strftime("%Y-%m-%d %H:%M:%S")
                        else:
                            time_str = str(chat_time)
                        content = item.get("chat", "")
                        if content.startswith("ai"):
                            chat_list.append(f"【{time_str}】Mike{content[2:]}")
                        else:
                            chat_list.append(f"【{time_str}】{content}")
                    else:
                        chat_list.append(item.get("chat", ""))
            chat_history = "\n".join(chat_list)
        else:
            chat_list = [item.get("chat", "") for item in rows if item.get("chat")]
            chat_history = "\n".join(chat_list)

        return {"status": "success", "user": userID, "data": chat_history}
    except Exception as e:
        return {"status": "error", "message": f"查询错误: {str(e)}"}
