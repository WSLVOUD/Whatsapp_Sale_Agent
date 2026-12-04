from fastapi import APIRouter, HTTPException
from common_func.client_data import get_db_connection
from aiomysql import Error
import aiomysql
from typing import Optional
from pydantic import BaseModel
from distributor import EmailDistributor
ds_router = APIRouter(
    prefix="/ds",  # 接口前缀
    tags=["简历表格相关接口"],  # 接口文档分类标签
    responses={404: {"description": "Not found"}},  # 通用响应配置
)

@ds_router.post("/resume")
async def insert_ai_resume_analysis(
    name: str,
    ai_judgment: str,
    ai_score: int = None,
    ai_reason: str = None
):
    """
    向Resumes表插入AI简历分析结果
    
    
    返回值：
    - bool: 插入成功返回True，失败返回False
    """
    # 1. 参数校验（避免非法数据插入）
    # 校验姓名
    if not isinstance(name, str) or len(name.strip()) == 0 or len(name) > 15:
        print(f"参数错误：姓名必须是非空字符串且长度≤15，当前值：{name}")
        return False
    
    # 校验AI评分
    if ai_score is not None:
        if not isinstance(ai_score, int) or not (0 <= ai_score <= 100):
            print(f"参数错误：AI评分必须是0-100的整数，当前值：{ai_score}")
            return False
    
    # 转换布尔值为数字（适配tinyint字段）
    if ai_judgment == 'true':
        ai_judgment_val = 1
    else: 
        ai_judgment_val = 0


    try:
        # 获取连接
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
        
            # 插入SQL语句（使用参数化查询，防止SQL注入）
                insert_sql = """
                INSERT INTO Resumes (name, ai_judgment, ai_score, ai_reason)
                VALUES (%s, %s, %s, %s)
                """
                
                # 执行插入
                await cursor.execute(insert_sql, (name.strip(), ai_judgment_val, ai_score, ai_reason))
                
                # 提交事务
                await connection.commit()
            
                # 获取插入的ID（可选，便于后续追踪）
                insert_id = cursor.lastrowid

        
                return True
    
    except Error as e:

        return False
    


from distributor import email_distributor
@ds_router.get("/api/assign")
async def assign_agent():
    """
    获取下一个客服链接（轮询分配）
    前端调用此接口获取应该分配给用户的客服WhatsApp链接
    """
    try:
        result = email_distributor.get_next_business_email()
        return {"state": "success", "email": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"分配失败: {str(e)}")





