"""每日00:30执行脚本，自动检测客户掉落公海"""
import asyncio
import os
import aiomysql
from typing import List, Dict, Any, Optional
from datetime import datetime
import schedule
import time
import logging

# 1. 先配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(),  # 输出到控制台
        logging.FileHandler('public_sea.log')  # 可选：同时输出到文件
    ]
)

# 2. 再创建 logger
logger = logging.getLogger(name='公海日志')

class MySQLDatabase:
    def __init__(self):
        password = os.getenv("WHATSAPP_DB_PASSWORD")
        if not password:
            raise RuntimeError(
                "WHATSAPP_DB_PASSWORD is required; no default credential is allowed")
        self.config = {
            'host': '127.0.0.1',
            'port': 5455,
            'db': 'rag_flow',
            'user': 'root',
            'password': password,
            'charset': 'utf8mb4',
            'autocommit': True
        }
        self.pool = None

    async def connect(self):
        """创建连接池"""
        try:
            self.pool = await aiomysql.create_pool(**self.config)
            logger.info("数据库连接池创建成功")
        except Exception as e:
            logger.error(f"创建数据库连接池失败: {e}")
            raise

    async def close(self):
        """关闭连接池"""
        try:
            if self.pool:
                self.pool.close()
                await self.pool.wait_closed()
                logger.info("数据库连接池已关闭")
        except Exception as e:
            logger.error(f"关闭数据库连接池失败: {e}")
            raise

    async def get_customers_from_sales(self, recipient: str) -> List[Dict[str, Any]]:
        """根据销售员姓名查询所有非公海客户"""
        try:
            async with self.pool.acquire() as conn:
                async with conn.cursor(aiomysql.DictCursor) as cursor:
                    sql = "SELECT phone_number, time FROM sales WHERE recipient = %s AND state_follow NOT IN (3, 4, 5)"
                    await cursor.execute(sql, (recipient,))
                    results = await cursor.fetchall()
                    logger.info(f"为销售员 {recipient} 查询到 {len(results)} 个非公海客户")
                    return results
        except aiomysql.Error as e:
            logger.error(f"查询销售员 {recipient} 的客户数据时发生数据库错误: {e}")
            raise
        except Exception as e:
            logger.error(f"查询销售员 {recipient} 的客户数据时发生未知错误: {e}")
            raise

    async def update_state(self, phone_number: str, recipient_name: str, reason: str = None) -> int:
        """
        根据phone_number更新客户跟进状态为4（公开开放）
        
        逻辑说明：
        1. 先更新customers表：只有当recipient匹配时才更新为4
        2. 如果customers更新成功（rowcount > 0），再更新sales表所有该phone_number的记录为4
        3. 如果customers更新失败（rowcount = 0），说明该客户当前不归recipient_name负责，跳过sales更新
        
        Args:
            phone_number: 客户电话
            recipient_name: 当前操作人（销售员姓名）
            reason: 更新原因（如：超过90天未跟进、超过365天未成交等）
        
        Returns:
            总共更新的记录数（customers + sales）
        """
        updated_count = 0
        now_time = datetime.now()
        
        try:
            # 参数验证
            if not phone_number or not recipient_name:
                logger.warning(f"更新状态失败: phone_number或recipient_name为空")
                return 0
                
            async with self.pool.acquire() as conn:
                async with conn.cursor() as cursor:
                    # 1. 先更新 customers 表：只有recipient匹配时才更新
                    #    同时更新 return_reason, return_time, return_counts
                    from repositories.crm_customer_write_repository import mark_returned
                    await mark_returned(cursor, phone_number, recipient_name,
                                        reason, now_time)
                    customers_updated = cursor.rowcount
                    updated_count += customers_updated
                    # 客户级状态变更后清掉按业务员的旧状态：
                    # 工作台列表读 COALESCE(cs.state_follow, c.state_follow)，
                    # 不清的话自动掉落公海的客户仍会留在原业务员页签里。
                    from repositories.crm_state_write_repository import (
                        clear_recipient_state_follow)
                    await clear_recipient_state_follow(cursor, phone_number)
                    logger.info(f"客户 {phone_number} 在customers表更新了 {customers_updated} 条记录, 原因: {reason}")
                    
                    # 2. 只有customers更新成功时，才更新sales表
                    if customers_updated > 0:
                        from repositories.crm_sales_write_repository import set_state_follow_by_phone
                        sales_updated = await set_state_follow_by_phone(cursor, phone_number, 4)
                        updated_count += sales_updated
                        logger.info(f"客户 {phone_number} 在sales表更新了 {sales_updated} 条记录")
                    else:
                        logger.info(f"客户 {phone_number} 当前不归 {recipient_name} 负责，跳过sales表更新")
                    
                    logger.info(f"客户 {phone_number} 状态更新完成，总共更新 {updated_count} 条记录")
                    return updated_count
                    
        except aiomysql.Error as e:
            logger.error(f"更新客户 {phone_number} 状态时发生数据库错误: {e}, recipient: {recipient_name}, reason: {reason}")
            raise
        except Exception as e:
            logger.error(f"更新客户 {phone_number} 状态时发生未知错误: {e}, recipient: {recipient_name}, reason: {reason}")
            raise

    async def get_firstchat(self, phone_number: str, recipient_name: str, cus: bool) -> Optional[datetime]:
        """
        查询销售员第一次发送信息的时间
        
        Args:
            phone_number: 客户电话
            recipient_name: 销售员姓名
            cus: True表示查询客户（role='user'），False表示查询销售员（role!='user'）
        
        Returns:
            销售员第一次发送信息的时间（datetime对象），如果没有找到则返回None
        """
        try:
            # 参数验证
            if not phone_number or not recipient_name:
                logger.warning(f"查询首次聊天时间失败: phone_number或recipient_name为空")
                return None
                
            conversation_id = f"{phone_number}+ '+' +{recipient_name}"  # 修正拼接方式
            role_type = "客户" if cus else "销售员"
            
            async with self.pool.acquire() as conn:
                async with conn.cursor(aiomysql.DictCursor) as cursor:
                    # 查询销售员（role != 'user'）发送的第一条消息，按时间升序排列
                    if cus:
                        sql = """
                            SELECT message_time 
                            FROM chat_history_archive 
                            WHERE conversation_id = %s AND role = 'user'
                            ORDER BY message_time ASC 
                            LIMIT 1
                        """
                        logger.debug(f"查询客户 {phone_number} 与销售员 {recipient_name} 的首次聊天时间")
                    else: 
                        sql = """
                            SELECT message_time 
                            FROM chat_history_archive 
                            WHERE conversation_id = %s AND role != 'user'
                            ORDER BY message_time ASC 
                            LIMIT 1
                        """
                        logger.debug(f"查询销售员 {recipient_name} 与客户 {phone_number} 的首次聊天时间")
                    
                    await cursor.execute(sql, (conversation_id,))
                    result = await cursor.fetchone()
                    
                    if result:
                        first_time = result.get("message_time")
                        logger.info(f"找到{role_type} {recipient_name} 与客户 {phone_number} 的首次聊天时间: {first_time}")
                        return first_time
                    else:
                        #logger.info(f"未找到{role_type} {recipient_name} 与客户 {phone_number} 的聊天记录")
                        return None
                        
        except aiomysql.Error as e:
            logger.error(f"查询客户 {phone_number} 与销售员 {recipient_name} 的首次聊天时间时发生数据库错误: {e}, cus: {cus}")
            raise
        except Exception as e:
            logger.error(f"查询客户 {phone_number} 与销售员 {recipient_name} 的首次聊天时间时发生未知错误: {e}, cus: {cus}")
            raise
            
    


async def oldman():
    """老人规则的客户公开检测"""
    db = MySQLDatabase()
    recipient_list = ["elian.zhu", "johnny"]  # 老人销售员姓名列表
    
    try:
        # 建立连接
        await db.connect()
        
        for sale_name in recipient_list:
            customers = await db.get_customers_from_sales(recipient=sale_name)
            
            for customer in customers:
                #老人规则的第一次判断
                # 获取 time 字段
                now_time = datetime.now()
                last_time = customer.get("time")
                phone_number = customer.get("phone_number")
                
                # 判断 time 是否存在
                if last_time is None:
                    #print(f"客户 {customer.get('phone_number')} 没有 time 字段，跳过")
                    continue
                
                # 计算时间差（当前时间 - 记录时间）
                time_diff = now_time - last_time
                logger.info(f"客户 {phone_number} 距离上次跟进已 {time_diff.days} 天，pass不处理")
                # 如果最近的聊天时间差超过90天未跟进，执行更新
                if time_diff.days > 90:
                    logger.info(f"客户 {phone_number} 距离上次跟进已 {time_diff.days} 天，超过90天未持续跟进")
                    
                    # 执行更新
                    updated = await db.update_state(
                        phone_number=phone_number,
                        recipient_name=sale_name,
                        reason="老人规则:客户超过90天未持续跟进"

                    )
                    continue  # 已执行更新，跳过后续判断
                    
                #第二次判断,从销售的第一个消息发送时间到今天，如果超过365天未成交，执行更新
                first_time = await db.get_firstchat(phone_number=phone_number, recipient_name=sale_name, cus=False)
                if first_time:
                    # 计算时间差
                    time_diff = now_time - first_time
                    if time_diff.days > 365:
                        logger.info(f"客户 {phone_number} 距离上次跟进已 {time_diff.days} 天，超过365天未成交")
                        updated = await db.update_state(
                            phone_number=phone_number,
                            recipient_name=sale_name,
                            reason="老人规则:客户超过365天未成交"
                        )

    except Exception as e:
        logger.info(f"发生错误: {e}")
    finally:
        # 关闭连接
        await db.close()




async def newbie():
    """新人规则的客户公开检测"""
    db = MySQLDatabase()
    recipient_list = ["flori.fan", "ethan.dai"]  # 新人销售员姓名列表
    
    try:
        # 建立连接
        await db.connect()
        
        for sale_name in recipient_list:
            customers = await db.get_customers_from_sales(recipient=sale_name)
            
            for customer in customers:
                #新人规则的第一次判断
                # 获取 time 字段
                now_time = datetime.now()
                last_time = customer.get("time")
                phone_number = customer.get("phone_number")
                
                # 判断最近的一次聊天 time 是否存在
                if last_time is None:
                    #print(f"客户 {customer.get('phone_number')} 没有 time 字段，跳过")
                    continue
                
                # 计算时间差（当前时间 - 记录时间）
                time_diff = now_time - last_time
                
                # 如果时间差超过15天未跟进，执行更新
                if time_diff.days > 15:
                    logger.info(f"客户 {phone_number} 距离上次跟进已 {time_diff.days} 天，超过15天未持续跟进")
                    
                    # 执行更新
                    updated = await db.update_state(
                        phone_number=phone_number,
                        recipient_name=sale_name,
                        reason="新人规则:客户超过15天未持续跟进"
                    )
                    logger.info(f"  更新了 {updated} 条记录")
                    continue  # 已执行更新，跳过后续判断
                    
                #第二次判断,从销售的第一个消息发送时间到今天，是否超过60天，客户还没有成交，执行更新
                first_time = await db.get_firstchat(phone_number=phone_number, recipient_name=sale_name, cus=False)
                if first_time:
                    # 计算时间差
                    time_diff = now_time - first_time
                    if time_diff.days > 60:
                        logger.info(f"客户 {phone_number} 距离上次跟进已 {time_diff.days} 天，超过60天未成交")
                        updated = await db.update_state(
                            phone_number=phone_number,
                            recipient_name=sale_name,
                            reason="新人规则:客户超过60天未成交"
                        )
                #没有记录，说明销售没有回过客户，这是第一次接触客户
                else:
                    #第三次判断，看客户发送的第一条消息的时间，超过7天不接触客户就执行更新
                    real_first_time = await db.get_firstchat(phone_number=phone_number, recipient_name=sale_name, cus=True)
                    if real_first_time:
                    # 计算时间差
                        time_diff = now_time - real_first_time
                        if time_diff.days > 7:
                            logger.info(f"客户 {phone_number} 超过7天未跟进")
                            updated = await db.update_state(
                                phone_number=phone_number,
                                recipient_name=sale_name,
                                reason="新人规则:客户超过7天未跟进"
                            )
  
    except Exception as e:
        print(f"发生错误: {e}")
    finally:
        # 关闭连接
        await db.close()

async def main():
    """执行所有规则"""
    print(f"\n{'='*50}")
    print(f"开始执行客户公开检测任务: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'='*50}\n")
    
    # 执行老人规则
    await oldman()
    
    # 执行新人规则
    await newbie()
    
    print(f"\n{'='*50}")
    print(f"任务执行完成: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'='*50}\n")


def run_async_main():
    """同步包装器，用于调度器调用"""
    asyncio.run(main())


def run_scheduler():
    """运行调度器"""
    # 设置每天00:30执行
    schedule.every().day.at("00:30").do(run_async_main)
    
    print(f"调度器已启动，将在每天 00:30 执行客户公开检测任务")
    print(f"当前时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("按 Ctrl+C 停止程序\n")
    
    # 立即执行一次（可选）
    run_async_main()
    
    # 持续运行
    while True:
        schedule.run_pending()
        time.sleep(60)  # 每分钟检查一次


if __name__ == "__main__":
    try:
        run_scheduler()
    except KeyboardInterrupt:
        print("\n\n程序已手动停止")