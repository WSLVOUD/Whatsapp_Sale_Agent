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
folder_name = "INBOX"  # 收件箱

# 需要过滤的发件人（不记录此发件人的邮件）
FILTERED_SENDERS = [
    "noah.zhang@isemc.com"
]

# 邮件文件存储路径
MAIL_STORAGE_BASE = "/data/received_mails"

# 日志配置
LOG_FILE = "receive_mail.log"

def setup_logger():
    """配置日志记录器"""
    logger = logging.getLogger('receive_mail')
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

    以前转成 UTC 后直接入库，CRM 又把库里的值原样显示，
    结果所有邮件时间都比邮箱客户端里看到的早 8 小时
    （例：客户端 10-24 05:25 → 页面显示 10-23 21:25）。
    CRM 其它数据（聊天记录）都是北京时间，这里保持一致。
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


def get_mail_file_path(account_email, uid, send_date):
    """
    生成收件箱邮件文件路径
    格式: /data/mails/received/{account_local_part}/{year}/{uid}.eml
    """
    local_part = account_email.split('@')[0]
    year = send_date.strftime('%Y')
    
    file_path = os.path.join(MAIL_STORAGE_BASE, local_part, year, f"{uid}.eml")
    return file_path


def should_filter_sender(sender_email):
    """
    检查发件人是否需要被过滤
    
    Args:
        sender_email: 发件人邮箱地址
    
    Returns:
        bool: True表示需要过滤（跳过），False表示不过滤
    """
    if not sender_email:
        return False
    
    sender_lower = sender_email.lower().strip()
    
    for filtered_sender in FILTERED_SENDERS:
        if filtered_sender.lower().strip() == sender_lower:
            return True
    
    return False


async def save_mail_to_disk(uid, account_email, send_date, raw_email_bytes):
    """保存完整的邮件到磁盘（如果文件已存在则跳过）"""
    file_path = get_mail_file_path(account_email, uid, send_date)
    
    # 如果文件已存在，跳过保存
    if os.path.exists(file_path):
        return file_path
    
    # 确保目录存在
    os.makedirs(os.path.dirname(file_path), exist_ok=True)
    
    # 写入文件
    with open(file_path, 'wb') as f:
        f.write(raw_email_bytes)
    
    return file_path


# ==================== 纯邮件客户自动入库 ====================
# 目的一：只有邮箱、没有 WhatsApp 手机号的询盘，也要出现在「客户管理」里
# 做法：收到一封新邮件时，如果发件人邮箱还不是任何客户，就建一条占位客户
#       phone_number = 'email-<md5前12位>'（不用来发 WhatsApp，只是个唯一键）
#       同时写 customer_contacts，保证按负责人筛选能看到
# 详情见 tools 里的一次性导入脚本，逻辑保持一致。

import hashlib
import re

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_NAME_RE = re.compile(r'^\s*"?([^"<]{2,40})"?\s*<')

# 这些域名/关键词的邮件不进客户池（系统通知、推广、货代、自家）
_SKIP_EMAIL_PARTS = (
    "isemc.com", "mingdao", "mingdaoyun", "wetransfer", "noreply", "no-reply",
    "postmaster", "mailer-daemon", "weixin.qq.com", "aioseo", "icopify",
    "semrush.com", "amassfreight.com", "kaiyuancn.com", "penavico",
    "ecuworldwide", "brevosend.com",
)

# 主题命中这些词才算询盘（含客户常见的拼写错误：inquery / viedo / qoutation）
_INQUIRY_KW = (
    "inquiry", "inquery", "enquiry", "enquir", "quotation", "qoutation", "quote",
    "rfq", "price", "requirement", "viedo", "video", "led", "lcd", "screen",
    "display", "panel", "project", "询价", "报价", "需求", "采购",
)


def _email_only_phone(email: str) -> str:
    """给纯邮件客户生成占位号码（稳定、唯一、不冲突真实号码）"""
    return "email-" + hashlib.md5(email.lower().encode()).hexdigest()[:12]


async def ensure_email_customer(cursor, sender_raw: str, subject: str, recipient: str):
    """
    收到新邮件时调用：发件人不是已知客户 → 自动建一条「邮箱客户」。

    只在「主题像询盘」且发件人不在排除名单时建，避免把推广/货代/系统通知写进客户表。
    返回 True 表示新建了客户。
    """
    try:
        m = _EMAIL_RE.search(sender_raw or "")
        if not m or not recipient:
            return False
        email = m.group(0).lower()
        if any(bad in email for bad in _SKIP_EMAIL_PARTS):
            return False
        if not any(k in (subject or "").lower() for k in _INQUIRY_KW):
            return False

        # 已经是客户（按邮箱匹配）就不动
        await cursor.execute("SELECT 1 FROM customers WHERE LOWER(email)=%s LIMIT 1", (email,))
        if await cursor.fetchone():
            return False

        phone = _email_only_phone(email)
        await cursor.execute("SELECT 1 FROM customers WHERE phone_number=%s LIMIT 1", (phone,))
        if await cursor.fetchone():
            return False

        nm = _NAME_RE.match(sender_raw or "")
        pushname = (nm.group(1).strip() if nm else "") or email.split("@")[0][:40]

        from repositories.crm_customer_write_repository import insert_email_customer
        await insert_email_customer(
            cursor, phone, pushname[:60], recipient, email)
        await cursor.execute(
            "INSERT IGNORE INTO customer_contacts (phone_number, recipient) VALUES (%s, %s)",
            (phone, recipient))
        if logger:
            logger.info(f"[邮件客户] 新建 {email} → {phone}（负责人 {recipient}）")
        return True
    except Exception as e:
        if logger:
            logger.error(f"[邮件客户] 建客户失败 {sender_raw}: {e}")
        return False


async def batch_insert_received_mails(mails_data: List[Dict]):
    """
    批量插入收件箱邮件记录
    
    Args:
        mails_data: 每个元素是一个字典，包含邮件所有信息
            {
                'uid': int,
                'subject': str,
                'sender': str,
                'send_date': datetime,
                'recipient_list': str,
                'file_path': str,
                'account_email': str,
                'raw_email_bytes': bytes
            }
    """
    if not mails_data:
        if logger:
            logger.info("没有数据需要插入")
        return True
    
    try:
        async with get_db_connection() as connection:
            async with connection.cursor() as cursor:
                
                insert_sql = """
                    INSERT IGNORE INTO received_mails 
                    (uid, subject, sender, send_date, recipient_list, file_path, account_email, folder)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """
                
                success_count = 0
                
                for mail in mails_data:
                    try:
                        await cursor.execute(insert_sql, (
                            mail['uid'],
                            mail['subject'],
                            mail['sender'],
                            mail['send_date'],
                            mail['recipient_list'],
                            mail['file_path'],
                            mail['account_email'],
                            'INBOX'
                        ))
                        
                        if cursor.rowcount > 0:
                            success_count += 1
                            # 新邮件的发件人如果还不是客户 → 自动建「邮箱客户」，
                            # 让纯邮件询盘也能出现在客户管理里（见 ensure_email_customer）
                            _rec = next((a["name"] for a in EMAIL_ACCOUNTS
                                         if a["username"] == mail.get("account_email")), "")
                            await ensure_email_customer(
                                cursor, mail.get("sender") or "",
                                mail.get("subject") or "", _rec)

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
            logger.error(f"批量插入收件箱邮件记录失败: {e}")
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


def fetch_received_mails_from_imap(account_config, time_filter=None):
    """
    从IMAP获取收件箱邮件完整数据（包括原始邮件内容）
    
    Args:
        account_config: 邮箱账号配置
        time_filter: 时间过滤，例如 'SINCE "01-Jun-2026" BEFORE "02-Jun-2026"' 或 None表示所有邮件
    """
    username = account_config['username']
    password = account_config['password']
    
    try:
        mail = imaplib.IMAP4_SSL(imap_server)
        mail.login(username, password)
        
        # 选择收件箱
        status, messages = mail.select(f'"{folder_name}"')
        if status != 'OK':
            if logger:
                logger.error(f"无法选择收件箱: {username}")
            mail.logout()
            return []
        
        # 构建搜索条件
        search_criteria = "ALL"
        if time_filter:
            search_criteria = time_filter
        
        # 使用UID搜索
        status, msg_uids = mail.uid('SEARCH', None, search_criteria)
        if status != 'OK':
            if logger:
                logger.error(f"搜索邮件失败: {username}")
            mail.logout()
            return []
        
        uid_list = msg_uids[0].split()
        
        if logger:
            logger.info(f"{username} 找到 {len(uid_list)} 封邮件")
        
        mails_data = []
        
        total_processed = 0
        success_count = 0
        skip_count = 0
        filtered_count = 0
        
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
                sender_str = decode_header_value(msg.get('From', ''))
                recipient_str = decode_header_value(msg.get('To', ''))
                cc_str = decode_header_value(msg.get('Cc', ''))
                date_str = msg.get('Date', '')
                
                # 提取发件人邮箱地址
                sender_emails = extract_recipient_emails(sender_str)
                sender_email = sender_emails[0] if sender_emails else ''
                
                # 检查是否需要过滤此发件人
                if should_filter_sender(sender_email):
                    filtered_count += 1
                    if logger:
                        logger.debug(f"过滤邮件 uid={uid}, 发件人: {sender_email}")
                    continue
                
                # 合并收件人和抄送（完整的收件人列表）
                all_recipients = recipient_str
                if cc_str:
                    all_recipients = f"{recipient_str}, {cc_str}" if recipient_str else cc_str
                
                # 解析日期
                send_date = parse_email_date(date_str)
                
                if not sender_email or not send_date:
                    skip_count += 1
                    continue
                
                # 生成文件路径
                file_path = get_mail_file_path(username, uid, send_date)
                
                success_count += 1
                
                # 保存邮件原始字节和元数据
                mails_data.append({
                    'uid': uid,
                    'subject': subject[:500],
                    'sender': sender_email,
                    'send_date': send_date,
                    'recipient_list': all_recipients[:500] if all_recipients else None,
                    'file_path': file_path,
                    'account_email': username,
                    'raw_email_bytes': raw_email_bytes
                })
                
            except Exception as e:
                if logger:
                    logger.error(f"处理邮件 {uid_bytes} 时出错: {e}")
                continue
        
        mail.close()
        mail.logout()
        
        if logger:
            logger.info(f"{username} 统计信息: 总共处理 {total_processed} 封邮件, 成功读取 {success_count} 封, 过滤 {filtered_count} 封, 跳过 {skip_count} 封")
        
        return mails_data
        
    except imaplib.IMAP4.error as e:
        if logger:
            logger.error(f"IMAP 操作错误 ({username}): {e}")
        return []
    except Exception as e:
        if logger:
            logger.error(f"发生未知错误 ({username}): {e}")
        return []


async def get_existing_uids(account_email):
    """获取数据库中已存在的收件箱邮件UID"""
    try:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT uid FROM received_mails WHERE account_email = %s",
                    (account_email,)
                )
                results = await cursor.fetchall()
                return {row['uid'] for row in results}
    except Exception as e:
        if logger:
            logger.error(f"获取已存在UID失败: {e}")
        return set()


async def sync_received_mails_for_account(account_config, time_filter=None):
    """同步单个账号的收件箱邮件到数据库和磁盘"""
    username = account_config['username']
    name = account_config['name']
    
    if logger:
        logger.info(f"开始同步账号收件箱: {name} ({username})")
    
    try:
        # 1. 获取已存在的邮件UID（避免重复处理）
        existing_uids = await get_existing_uids(username)
        if logger:
            logger.info(f"数据库中已存在 {len(existing_uids)} 封邮件的记录")
        
        # 2. 从IMAP获取邮件数据
        mails_data = fetch_received_mails_from_imap(account_config, time_filter)
        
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
                    mail['account_email'], 
                    mail['send_date'], 
                    mail['raw_email_bytes']
                )
                save_count += 1
            except Exception as e:
                if logger:
                    logger.error(f"保存邮件 uid={mail['uid']} 到磁盘失败: {e}")
        
        if logger:
            logger.info(f"成功保存 {save_count}/{len(new_mails)} 封邮件到磁盘")
        
        # 5. 批量插入数据库
        success = await batch_insert_received_mails(new_mails)
        
        if success:
            if logger:
                logger.info(f"账号 {username} 收件箱同步完成")
        else:
            if logger:
                logger.error(f"账号 {username} 收件箱同步失败")
            
        return success
        
    except Exception as e:
        if logger:
            logger.error(f"同步账号 {username} 收件箱时出错: {e}")
        return False


async def sync_all_accounts(is_initial_sync=False):
    """
    同步所有账号的收件箱邮件
    
    Args:
        is_initial_sync: 是否为首次同步（True=获取所有历史邮件，False=只获取昨天的邮件）
    """
    await init_db_pool()
    
    try:
        # 生成时间过滤条件
        if is_initial_sync:
            time_filter = None  # 首次同步获取所有邮件
            if logger:
                logger.info("执行首次全量收件箱同步")
        else:
            time_filter = generate_time_filter(days_offset=1)  # 日常同步获取昨天的邮件
            if logger:
                logger.info("执行日常增量收件箱同步 (昨天)")
        
        success_count = 0
        fail_count = 0
        
        for account_config in EMAIL_ACCOUNTS:
            try:
                success = await sync_received_mails_for_account(account_config, time_filter)
                if success:
                    success_count += 1
                else:
                    fail_count += 1
            except Exception as e:
                if logger:
                    logger.error(f"同步账号 {account_config['username']} 失败: {e}")
                fail_count += 1
        
        if logger:
            logger.info(f"所有账号收件箱同步完成: 成功 {success_count}/{len(EMAIL_ACCOUNTS)}, 失败 {fail_count}/{len(EMAIL_ACCOUNTS)}")
        
    finally:
        await close_db_pool()


def run_daily_sync():
    """定时执行的日常收件箱同步任务"""
    if logger:
        logger.info("开始执行日常收件箱邮件同步")
    asyncio.run(sync_all_accounts(is_initial_sync=False))
    if logger:
        logger.info("日常收件箱邮件同步完成")


def run_initial_sync():
    """首次全量收件箱同步"""
    if logger:
        logger.info("开始执行首次全量收件箱邮件同步")
    asyncio.run(sync_all_accounts(is_initial_sync=True))
    if logger:
        logger.info("首次全量收件箱同步完成")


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
            print("  python receive_mail.py --initial    # 首次全量同步")
            print("  python receive_mail.py --daily      # 执行一次日常同步")
            print("  python receive_mail.py              # 启动定时任务模式")
    else:
        # 启动定时任务模式 - 只有这里才记录日志
        logger = setup_logger()
        logger.info("启动定时收件箱邮件同步服务")
        logger.info("将在每天 00:20 执行同步任务（比发件箱晚30分钟）")
        
        # 设置定时任务：每天00:20执行（比发件箱晚20分钟，避免资源冲突）
        schedule.every().day.at("00:20").do(run_daily_sync)
        
        # 也可以立即执行一次，确保服务启动时数据是最新的
        logger.info("立即执行一次同步以更新数据")
        run_daily_sync()
        
        # 持续运行定时任务
        try:
            while True:
                schedule.run_pending()
                time.sleep(60)  # 每分钟检查一次
        except KeyboardInterrupt:
            logger.info("收件箱同步服务已停止")