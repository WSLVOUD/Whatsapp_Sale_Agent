"""Phase 25 · dbchat 管理/查询路由（删除历史、最新消息）。"""
from typing import Optional

from aiomysql import Error
from fastapi import APIRouter, Header

from common_func.client_data import canonical_recipient, get_db_connection

db_manage_router = APIRouter(
    prefix="/db",
    tags=["测试用聊天相关接口"],
    responses={404: {"description": "Not found"}},
)


@db_manage_router.delete("/chat_history")
async def delete_client_by_phone(phone_number: Optional[str] = None,
                                 conversation_id: Optional[str] = None,
                                 x_internal_token: Optional[str] = Header(None)):
    from common_func.internal_token import check_crm_token
    check_crm_token(x_internal_token)
    if not phone_number and not conversation_id:
        return {"action": False, "message": "必须提供电话号码或会话ID"}
    if phone_number and conversation_id:
        return {"action": False, "message": "不能同时提供电话号码和会话ID，请选择其中一个参数"}
    if phone_number and not isinstance(phone_number, str):
        return {"action": False, "message": "电话号码必须为字符串类型"}
    if conversation_id and not isinstance(conversation_id, str):
        return {"action": False, "message": "会话ID必须为字符串类型"}

    try:
        from repositories.messaging.message_write_repository import MessageWriteRepository
        result = await MessageWriteRepository(get_db_connection).delete_chat_history(
            phone_number=phone_number, conversation_id=conversation_id)
        if result is None:
            if phone_number:
                return {"action": False, "message": f"未找到电话号码 {phone_number} 的记录"}
            return {"action": False, "message": f"未找到会话ID {conversation_id} 的记录"}

        if phone_number:
            label, target, table, noun = "电话号码", phone_number, "conversations", "记录"
        else:
            label, target, table, noun = "会话ID", conversation_id, "sales", "销售记录"

        if result["remaining"] == 0 and result["affected"] == result["total"]:
            return {
                "action": True,
                "message": f"成功删除{label} {target} 的 {result['affected']} 条{noun}",
                "deleted_count": result["affected"],
                "table": table,
            }
        return {
            "action": False,
            "message": (
                f"删除异常：预期删除{result['total']}条，"
                f"实际删除{result['affected']}条，剩余{result['remaining']}条"
            ),
        }
    except Error as e:
        error_msg = f"数据库操作错误: {str(e)}"
        print(error_msg)
        return {"action": False, "message": error_msg}


@db_manage_router.patch("/new_chat")
async def update_singlechat(id: int, value: str,
                           x_internal_token: Optional[str] = Header(None)):
    from common_func.internal_token import check_crm_token
    check_crm_token(x_internal_token)
    try:
        from repositories.messaging.message_write_repository import MessageWriteRepository
        affected_rows = await MessageWriteRepository(get_db_connection).update_chat_content(
            id, value)
        if affected_rows > 0:
            return {"status": "success", "message": "更新成功"}
        return {"status": "error", "message": "更新错误: 未找到记录"}
    except Error as e:
        print(f"修改数据库失败: {e}")
        return False


@db_manage_router.get("/new_chat")
async def get_new_chat(userID: str, role: str, recipient: str):
    try:
        recipient = canonical_recipient(recipient)
        if not recipient:
            return {"status": "failed", "message": "recipient 不能为空"}
        from repositories.messaging.message_repository import MessageRepository
        return await MessageRepository().get_latest_message(userID, recipient, role)
    except Error as e:
        return {"status": "error", "message": f"查询错误: {str(e)}"}
