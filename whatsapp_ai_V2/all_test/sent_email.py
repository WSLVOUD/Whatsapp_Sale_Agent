import imaplib
import email
from email.header import decode_header
from email.utils import parsedate_to_datetime, getaddresses
from email import policy
import pytz
from typing import List, Dict
import asyncio
from common_func.client_data import init_db_pool, close_db_pool, get_db_connection
import aiomysql
import os
from datetime import datetime, timedelta
import schedule
import time
import logging
import sys


# --- 配置信息 ---
# 多个邮箱账号配置
EMAIL_ACCOUNTS = [
    {
        "username": "johnny@isemc.com",
        "password": "rAKQ6EGQe897YNNe",
        "name": "johnny"
    },
    # 后续添加其他销售员
    {
        "username": "elian.zhu@isemc.com",
        "password": "KNFbiAFWAWH5siAe",
        "name": "elian.zhu"
    },
    {
        "username": "flori.fan@isemc.com", 
        "password": "L3isS9MKLZjxJHTJ",
        "name": "flori.fan"
    },

    {
        "username": "ethan.dai@isemc.com",
        "password": "nTy6joRxcAyCyc9t",
        "name": "ethan.dai"
    },
]

imap_server = "imap.exmail.qq.com"
folder_name = "Sent Messages"

# 邮件文件存储路径
MAIL_STORAGE_BASE = "/data/mails"

# 日志配置
LOG_FILE = "sent_mail.log"

def setup_logger():
    """配置日志记录器"""
    logger = logging.getLogger('sent_mail')
    logger.setLevel(logging.INFO)
    
    # 文件处理器
    file_handler = logging.FileHandler(LOG_FILE, encoding='utf-8')
    file_handler.setLevel(logging.INFO)
    
    # 格式化器
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    file_handler.setFormatter(formatter)
    
    # 避免重复添加处理器
    if not logger.handlers:
        logger.addHandler(file_handler)
    
    return logger

# 全局日志记录器
logger = None

def decode_header_value(value):
    """解码邮件头字段"""
    if value is None:
        return "未知"
    decoded_parts = []
    for part, encoding in decode_header(value):
        if isinstance(part, bytes):
            try:
                decoded_parts.append(part.decode(encoding or 'utf-8', errors='ignore'))
            except LookupError:
                decoded_parts.append(part.decode('utf-8', errors='ignore'))
        else:
            decoded_parts.append(part)
    return ''.join(decoded_parts)


def parse_email_date(date_str):
    """
    解析邮件日期并转换为**北京时间**（Asia/Shanghai）
    与 CRM 其它数据（聊天记录）保持一致；之前存 UTC 导致页面比邮箱客户端早 8 小时。
    """
    if not date_str:
        return None
    try:
        dt = parsedate_to_datetime(date_str)
        if dt.tzinfo is None:
            return dt
        return dt.astimezone(pytz.timezone("Asia/Shanghai")).replace(tzinfo=None)
    except:
        return None


def extract_recipient_emails(recipient_str):
    """
    从收件人字符串中提取纯净的邮箱地址列表
    输入: 'liuwei <vincent.liu@isemc.com>, "Iven Feng" <iven.feng@isemc.com>'
    输出: ['vincent.liu@isemc.com', 'iven.feng@isemc.com']
    """
    if not recipient_str:
        return []
    
    # 使用 email.utils.getaddresses 解析
    parsed = getaddresses([recipient_str])
    
    # 提取邮箱地址并转小写
    emails = []
    for name, addr in parsed:
        if addr and '@' in addr:
            emails.append(addr.lower().strip())
    
    return emails


def get_mail_file_path(sender_email, uid, send_date):
    """
    生成邮件文件路径
    格式: /data/mails/{sender_local_part}/{year}/{uid}.eml
    """
    local_part = sender_email.split('@')[0]
    year = send_date.strftime('%Y')
    
    file_path = os.path.join(MAIL_STORAGE_BASE, local_part, year, f"{uid}.eml")
    return file_path


async def save_mail_to_disk(uid, sender_email, send_date, raw_email_bytes):
    """保存完整的邮件到磁盘（如果文件已存在则跳过）"""
    file_path = get_mail_file_path(sender_email, uid, send_date)
    
    # 如果文件已存在，跳过保存
    if os.path.exists(file_path):
        return file_path
    
    # 确保目录存在
    os.makedirs(os.path.dirname(file_path), exist_ok=True)
    
    # 写入文件
    with open(file_path, 'wb') as f:
        f.write(raw_email_bytes)
    
    return file_path


async def batch_insert_sent_mails(mails_data: List[Dict]):
    """
    批量插入邮件记录到两个表
    mails_data: 每个元素是一个字典，包含邮件所有信息
    """
    if not mails_data:
        if logger:
            logger.info("没有数据需要插入")
        return True
    
    try:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                
                # 1. 插入 sent_mails 主表
                insert_mail_sql = """
                    INSERT IGNORE INTO sent_mails 
                    (uid, subject, sender, send_date, recipient_list, file_path, folder)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                """
                
                # 2. 插入 mail_recipients 明细表
                insert_recipient_sql = """
                    INSERT INTO mail_recipients (mail_id, recipient_email)
                    VALUES (%s, %s)
                """
                
                success_count = 0
                
                for mail in mails_data:
                    try:
                        # 先插入主表
                        await cursor.execute(insert_mail_sql, (
                            mail['uid'],
                            mail['subject'],
                            mail['sender'],
                            mail['send_date'],
                            mail['recipient_list'],
                            mail['file_path'],
                            'Sent Messages'
                        ))
                        
                        # 获取刚插入的mail_id
                        mail_id = cursor.lastrowid
                        
                        # 如果INSERT IGNORE跳过了（已存在），需要查询id
                        if mail_id == 0:
                            await cursor.execute(
                                "SELECT id FROM sent_mails WHERE sender = %s AND uid = %s AND folder = %s",
                                (mail['sender'], mail['uid'], 'Sent Messages')
                            )
                            result = await cursor.fetchone()
                            if result:
                                mail_id = result['id']
                            else:
                                continue
                        
                        # 插入收件人明细
                        if mail['recipient_emails']:
                            recipient_values = [
                                (mail_id, email_addr) 
                                for email_addr in mail['recipient_emails']
                            ]
                            await cursor.executemany(insert_recipient_sql, recipient_values)
                        
                        success_count += 1
                        
                    except Exception as e:
                        if logger:
                            logger.error(f"插入邮件 uid={mail['uid']} 失败: {e}")
                        continue
                
                await connection.commit()
                if logger:
                    logger.info(f"成功批量插入 {success_count}/{len(mails_data)} 条记录")
                return True
            
    except Exception as e:
        if logger:
            logger.error(f"批量插入邮件记录失败: {e}")
        return False


def generate_time_filter(days_offset=0):
    """
    生成IMAP时间过滤条件
    
    Args:
        days_offset: 偏移天数，0表示今天，1表示昨天
    Returns:
        str: IMAP搜索条件，例如 'SINCE "01-Jul-2026" BEFORE "02-Jul-2026"'
    """
    # 目标日期（考虑偏移）
    target_date = datetime.now() - timedelta(days=days_offset)
    
    # 格式化为 IMAP 需要的日期格式（DD-Mon-YYYY）
    date_str = target_date.strftime("%d-%b-%Y")
    
    # 第二天的日期（用于BEFORE条件）
    next_date = target_date + timedelta(days=1)
    next_date_str = next_date.strftime("%d-%b-%Y")
    
    # 返回过滤条件：从目标日期开始，到第二天之前
    return f'SINCE "{date_str}" BEFORE "{next_date_str}"'


def fetch_sent_mails_from_imap(account_config, time_filter=None):
    """
    从IMAP获取发件箱邮件完整数据（包括原始邮件内容）
    
    Args:
        account_config: 邮箱账号配置
        time_filter: 时间过滤，例如 'SINCE "01-Jun-2026" BEFORE "02-Jun-2026"' 或 None表示所有邮件
    """
    username = account_config['username']
    password = account_config['password']
    
    try:
        mail = imaplib.IMAP4_SSL(imap_server)
        mail.login(username, password)
        
        # 选择发件箱
        status, messages = mail.select(f'"{folder_name}"')
        if status != 'OK':
            mail.logout()
            return []
        
        # 构建搜索条件
        search_criteria = "ALL"
        if time_filter:
            search_criteria = time_filter
        
        # 使用UID搜索
        status, msg_uids = mail.uid('SEARCH', None, search_criteria)
        if status != 'OK':
            mail.logout()
            return []
        
        uid_list = msg_uids[0].split()
        
        mails_data = []
        
        total_processed = 0
        success_count = 0
        skip_count = 0
        
        for uid_bytes in uid_list:
            try:
                uid = int(uid_bytes.decode())
                total_processed += 1
                
                # 获取完整邮件（RFC822格式）
                status, msg_data = mail.uid('FETCH', uid_bytes, '(RFC822)')
                if status != 'OK':
                    continue
                
                raw_email_bytes = msg_data[0][1]
                if raw_email_bytes is None:
                    continue
                
                # 解析邮件
                msg = email.message_from_bytes(raw_email_bytes, policy=policy.default)
                
                # 提取元数据
                subject = decode_header_value(msg.get('Subject', '(无主题)'))
                recipient_str = decode_header_value(msg.get('To', ''))
                cc_str = decode_header_value(msg.get('Cc', ''))
                date_str = msg.get('Date', '')
                
                # 合并收件人和抄送
                all_recipients = recipient_str
                if cc_str:
                    all_recipients = f"{recipient_str}, {cc_str}" if recipient_str else cc_str
                
                # 解析日期
                send_date = parse_email_date(date_str)
                
                if not all_recipients or not send_date:
                    skip_count += 1
                    continue
                
                # 提取收件人邮箱列表
                recipient_emails = extract_recipient_emails(all_recipients)
                
                if not recipient_emails:
                    skip_count += 1
                    continue
                
                # 生成文件路径
                file_path = get_mail_file_path(username, uid, send_date)
                
                success_count += 1
                
                # 保存邮件原始字节和元数据
                mails_data.append({
                    'uid': uid,
                    'subject': subject[:500],
                    'sender': username,
                    'send_date': send_date,
                    'recipient_list': all_recipients[:500],  # 完整收件人字符串（用于展示）
                    'recipient_emails': recipient_emails,    # 解析后的邮箱列表
                    'file_path': file_path,
                    'raw_email_bytes': raw_email_bytes       # 原始邮件内容（用于存磁盘）
                })
                
            except Exception as e:
                if logger:
                    logger.error(f"处理邮件 {uid_bytes} 时出错: {e}")
                continue
        
        mail.close()
        mail.logout()
        
        if logger:
            logger.info(f"{username} 统计信息: 总共处理 {total_processed} 封邮件, 成功读取 {success_count} 封, 跳过 {skip_count} 封")
        
        return mails_data
        
    except imaplib.IMAP4.error as e:
        if logger:
            logger.error(f"IMAP 操作错误 ({username}): {e}")
        return []
    except Exception as e:
        if logger:
            logger.error(f"发生未知错误 ({username}): {e}")
        return []

async def get_existing_uids(sender_email):
    """获取数据库中已存在的邮件UID"""
    try:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT uid FROM sent_mails WHERE sender = %s",
                    (sender_email,)
                )
                results = await cursor.fetchall()
                return {row['uid'] for row in results}
    except Exception as e:
        if logger:
            logger.error(f"获取已存在UID失败: {e}")
        return set()


async def sync_sent_mails_for_account(account_config, time_filter=None):
    """同步单个账号的发件箱邮件到数据库和磁盘"""
    username = account_config['username']
    name = account_config['name']
    
    if logger:
        logger.info(f"开始同步账号: {name} ({username})")
    
    try:
        # 1. 获取已存在的邮件UID（避免重复处理）
        existing_uids = await get_existing_uids(username)
        if logger:
            logger.info(f"数据库中已存在 {len(existing_uids)} 封邮件的记录")
        
        # 2. 从IMAP获取邮件数据
        mails_data = fetch_sent_mails_from_imap(account_config, time_filter)
        
        if not mails_data:
            if logger:
                logger.info(f"账号 {username} 没有新邮件需要同步")
            return True
        
        # 3. 过滤掉已存在的邮件
        new_mails = [mail for mail in mails_data if mail['uid'] not in existing_uids]
        
        if not new_mails:
            if logger:
                logger.info(f"所有 {len(mails_data)} 封邮件都已存在，无需同步")
            return True
        
        if logger:
            logger.info(f"发现 {len(new_mails)} 封新邮件需要同步（共 {len(mails_data)} 封，跳过 {len(mails_data) - len(new_mails)} 封已存在）")
        
        # 4. 保存新邮件文件到磁盘
        save_count = 0
        for mail in new_mails:
            try:
                await save_mail_to_disk(
                    mail['uid'], 
                    mail['sender'], 
                    mail['send_date'], 
                    mail['raw_email_bytes']
                )
                save_count += 1
            except Exception as e:
                if logger:
                    logger.error(f"保存邮件 uid={mail['uid']} 到磁盘失败: {e}")
        
        if logger:
            logger.info(f"成功保存 {save_count}/{len(new_mails)} 封邮件到磁盘")
        
        # 5. 批量插入数据库（两个表）
        success = await batch_insert_sent_mails(new_mails)
        
        if success:
            if logger:
                logger.info(f"账号 {username} 同步完成")
        else:
            if logger:
                logger.error(f"账号 {username} 同步失败")
            
        return success
        
    except Exception as e:
        if logger:
            logger.error(f"同步账号 {username} 时出错: {e}")
        return False


async def sync_all_accounts(is_initial_sync=False):
    """
    同步所有账号的邮件
    
    Args:
        is_initial_sync: 是否为首次同步（True=获取所有历史邮件，False=只获取昨天的邮件）
    """
    await init_db_pool()
    
    try:
        # 生成时间过滤条件
        if is_initial_sync:
            time_filter = None  # 首次同步获取所有邮件
            if logger:
                logger.info("执行首次全量同步")
        else:
            time_filter = generate_time_filter(days_offset=1)  # 日常同步获取昨天的邮件
            if logger:
                logger.info("执行日常增量同步 (昨天)")
        
        success_count = 0
        fail_count = 0
        
        for account_config in EMAIL_ACCOUNTS:
            try:
                success = await sync_sent_mails_for_account(account_config, time_filter)
                if success:
                    success_count += 1
                else:
                    fail_count += 1
            except Exception as e:
                if logger:
                    logger.error(f"同步账号 {account_config['username']} 失败: {e}")
                fail_count += 1
        
        if logger:
            logger.info(f"所有账号同步完成: 成功 {success_count}/{len(EMAIL_ACCOUNTS)}, 失败 {fail_count}/{len(EMAIL_ACCOUNTS)}")
        
    finally:
        await close_db_pool()


def run_daily_sync():
    """定时执行的日常同步任务"""
    if logger:
        logger.info("开始执行日常邮件同步")
    asyncio.run(sync_all_accounts(is_initial_sync=False))
    if logger:
        logger.info("日常邮件同步完成")


def run_initial_sync():
    """首次全量同步"""
    if logger:
        logger.info("开始执行首次全量邮件同步")
    asyncio.run(sync_all_accounts(is_initial_sync=True))
    if logger:
        logger.info("首次全量同步完成")


# 主程序入口
if __name__ == '__main__':
    import sys
    
    if len(sys.argv) > 1:
        if sys.argv[1] == '--initial':
            # 执行首次全量同步
            run_initial_sync()
        elif sys.argv[1] == '--daily':
            # 执行一次日常同步
            run_daily_sync()
        else:
            print("使用方法:")
            print("  python check.py --initial    # 首次全量同步")
            print("  python check.py --daily      # 执行一次日常同步")
            print("  python check.py              # 启动定时任务模式")
    else:
        # 启动定时任务模式 - 只有这里才记录日志
        logger = setup_logger()
        logger.info("启动定时邮件同步服务")
        logger.info("将在每天 24:00 (午夜) 执行同步任务")
        
        # 设置定时任务：每天24点执行
        schedule.every().day.at("00:00").do(run_daily_sync)
        
        # 也可以立即执行一次，确保服务启动时数据是最新的
        logger.info("立即执行一次同步以更新数据")
        run_daily_sync()
        
        # 持续运行定时任务
        try:
            while True:
                schedule.run_pending()
                time.sleep(60)  # 每分钟检查一次
        except KeyboardInterrupt:
            logger.info("服务已停止")