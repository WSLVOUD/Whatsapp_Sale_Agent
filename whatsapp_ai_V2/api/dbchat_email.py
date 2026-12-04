"""Phase 25 · dbchat 邮件路由（从 dbchat 拆出）。"""
from fastapi import APIRouter, Query

from common_func.client_data import get_db_connection

db_email_router = APIRouter(
    prefix="/db",
    tags=["测试用聊天相关接口"],
    responses={404: {"description": "Not found"}},
)


@db_email_router.get("/email/confirm")
async def confirm_email_receipt(
    phone_number: str = Query(..., description="客户电话"),
):
    """邮件确认接口，收件人点击链接后更新 confirm_time。"""
    try:
        from repositories.email_repository import EmailRepository
        result = await EmailRepository(get_db_connection).confirm_receipt(phone_number)
        if not result["found"]:
            return {"status": "info",
                    "message": "未找到待确认的邮件记录或已确认过"}
        if result["rowcount"] > 0:
            return {
                "status": "success",
                "message": "邮件确认成功，感谢您的确认!",
                "confirm_time": result["confirm_time"].strftime("%Y-%m-%d %H:%M:%S"),
                "recipient": result["recipient"],
            }
        return {"status": "info", "message": "该邮件已被确认过或未找到对应记录"}
    except Exception as e:
        print(f"邮件确认失败: {e}")
        return {"status": "error", "message": f"确认失败: {str(e)}"}
