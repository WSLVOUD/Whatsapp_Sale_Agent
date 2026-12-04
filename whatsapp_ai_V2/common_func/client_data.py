
from typing import Optional, List, Dict
import json
import re
import asyncio
import aiomysql
from aiomysql import Error
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException
from common_func.pmodels import ClueInsertRequest, ClueListItem, CustomerListItem, CustomerUpdateRequest, ClueUpdateRequest, BusinessInsertRequest, BusinessListItem, BusinessUpdateRequest, PublicCustomerListItem, PublicCustomerUpdateRequest
from common_func.client_data_utils import (
    canonical_recipient as _canonical_recipient_impl,
    outbound_sender_name as _outbound_sender_name_impl,
    timestamp_to_datetime as _timestamp_to_datetime_impl,
    poll_base as _poll_base_impl,
    is_poll_sales as _is_poll_sales_impl,
    quote_url as _quote_url_impl,
    quote_media_label as _quote_media_label_impl,
)
# Phase 21 §5.2：连接池实现迁到 common_func.db_infra；此处保留同名兼容入口。
from common_func.db_infra import (  # noqa: F401
    close_db_pool,
    get_db_connection,
    init_db_pool,
    register_schema_initializer,
)
from repositories.exceptions import EntityNotFoundError
import os
from dotenv import load_dotenv

load_dotenv()
BUSINESS_TIMEZONE = timezone(timedelta(hours=8))


from common_func.client_schema import (  # noqa: E402,F401
    _archive_instance_enabled,
    ensure_contact_isolation_schema,
)


# 根据phone_number查询所有字段
# Phase 25 · CP6d：legacy client 查询拆到 legacy_client_data，保留兼容导出。
from common_func.legacy_client_data import (  # noqa: E402,F401
    get_client_by_phone,
    customers_tables,
    get_recipient_by_phone,
    get_country_by_phone,
    delete_client_by_phone,
    query_client_by_phone,
    query_card_by_phone,
    update_client_email_by_phone,
    update_client_locker,
)

# Phase 25 · CP6h：引用解析拆到 quote_resolver，保留兼容导出。
from common_func.quote_resolver import (  # noqa: E402,F401
    _quote_url,
    _quote_media_label,
    _nearby_media_quote,
    resolve_quoted_text,
)
from common_func.message_history_data import pull_chat_history  # noqa: E402,F401


# Phase 25 · CP6g：sales 兼容函数拆到 sales_data，保留兼容导出。
from common_func.sales_data import (  # noqa: E402,F401
    get_sales_by_conversation,
    update_sales_info,
    check_pushname_exists,
    update_pushname_by_phone,
    insert_sales_record,
    update_customer_pushname,
    get_or_create_customer,
)


# Phase 25 · CP6n：客户 AI 状态拆到 customer_ai_state。
from common_func.customer_ai_state import (  # noqa: E402,F401
    set_client_emoji,
    sync_legacy_ai_state,
    set_ai_state,
    get_ai_state,
)


# Phase 25 · CP6k：对话历史格式化拆到 chat_history_data。
from common_func.chat_history_data import (  # noqa: E402,F401
    timestamp_to_datetime,
    dbchat_history,
)


# Phase 25 · CP6f：email/new_client 兼容入口拆到 email_data。
from common_func.email_data import (  # noqa: E402,F401
    insert_email_record,
    insert_NewClient,
    query_mails_by_recipient,
)


def canonical_recipient(recipient: str) -> str:
    """兼容包装：实现已迁至 common_func/client_data_utils.py。"""
    return _canonical_recipient_impl(recipient)


def outbound_sender_name(recipient: str) -> str:
    """兼容包装：实现已迁至 common_func/client_data_utils.py。"""
    return _outbound_sender_name_impl(recipient)


# ==================== 官网轮次推进（sales_round）====================
# 规则（业务确认）：
#   ① 只有「iSEMC 官网落地页进来的客户」才算 —— 官网会给客户预填一条消息，稳定部分是：
#        "Hi iSEMC team! I would like a faster, tailored reply.  My service code is: <码>"
#      后面的码每个客户都不一样，甚至可能为空，所以只认 "service code is" 这段固定文案。
#   ② 而且必须是「客户自己发来的消息」。
#   ③ 业务员自己先发消息建立的客户（第一条是我方发的）、老客户、群聊 → 一律不推进。
#   ④ **sam 的 IFP 客户（OMNIAI 站点）不推进** —— 轮次只分配给 elian/ethan/johnny/flori
#      这 4 个人。OMNIAI 站点的文案是 "Hi OmniAI team! ... My service code is: (Ref: OM...)"，
#      以前也被算进来了，导致 sam 的客户白吃掉一轮。
#      这里只认**官网预填的那句问候语**，客户自己正文里提到 omni 不算（避免误杀）。
#
# 所以判断条件 = 这条消息 role='user' 且正文归一化后含 WEBSITE_LEAD_MARK
#   且问候语不是其它品牌站（OmniAI）的
#   且归属业务员在 POLL_ORDER 里（查不到归属时就放宽，按文案判断）
# 并用 website_lead_advanced 表做幂等，保证同一个客户只推进一次。
WEBSITE_LEAD_MARK = "service code is"

# 其它品牌站点的**预填问候语**（只匹配消息开头那句，匹配客户正文会误杀）
OTHER_BRAND_GREETINGS = ("hi omniai team", "hi omni ai team", "hi omni-ai team")


def _poll_base(recipient: str) -> str:
    """兼容包装：实现已迁至 common_func/client_data_utils.py。"""
    return _poll_base_impl(recipient)


def _is_poll_sales(recipient: str, poll_sales: set) -> bool:
    """兼容包装：实现已迁至 common_func/client_data_utils.py。"""
    return _is_poll_sales_impl(recipient, poll_sales)


async def advance_round_if_website_lead(cursor, message_data):
    """官网客户发来第一条消息时，轮询指针 +1（其它来源一律不推进）"""
    try:
        chat = (message_data.get("chat") or "")
        if (message_data.get("role") or "") != "user":
            return
        # 归一化（换行/多空格/大小写都不影响），只认官网那段固定文案
        chat_norm = re.sub(r"\s+", " ", chat).strip().lower()
        if WEBSITE_LEAD_MARK not in chat_norm:
            return
        phone = message_data.get("phone_number") or ""
        if not phone or phone.endswith("@g.us") or phone.endswith("@newsletter"):
            return

        # ④-1 其它品牌站（OMNIAI）的线索归 sam，不消耗 iSEMC 轮次
        #      只匹配开头那句官网预填问候语，客户正文里提到 omni 不算
        if any(chat_norm.startswith(g) for g in OTHER_BRAND_GREETINGS):
            print(f"[轮询] {phone} 来自其它品牌站点（OmniAI），不推进")
            return

        # ④-2 归属业务员必须是轮询名单里的人（sam / 其它人 → 不推进）
        #      POLL_ORDER 在本文件靠后定义，这里运行时再取，避免提前引用
        poll_sales = {n.strip().lower() for n in POLL_ORDER}
        rec = message_data.get("recipient") or ""
        if not _poll_base(rec):
            # n8n 没传 recipient 时，退回查 customers 表
            await cursor.execute(
                "SELECT recipient FROM customers WHERE phone_number = %s LIMIT 1", (phone,))
            rec = ((await cursor.fetchone()) or {}).get("recipient") or ""
        if not _is_poll_sales(rec, poll_sales):
            print(f"[轮询] {phone} 归属业务员 {rec!r} 不在轮询名单，不推进")
            return

        # 幂等：同一个号码只推进一次（UltraMsg 重复回调 / 重试都不会重复消耗轮次）
        import warnings as _warnings
        with _warnings.catch_warnings():
            # INSERT IGNORE 命中主键时 PyMySQL 会发一条 Python Warning，这里静音
            _warnings.simplefilter("ignore")
            await cursor.execute(
                "INSERT IGNORE INTO website_lead_advanced (phone_number) VALUES (%s)", (phone,))
        if cursor.rowcount != 1:
            return

        # 客户在 customers 表里的 id（可能还没建，就记 0）
        await cursor.execute(
            "SELECT id FROM customers WHERE phone_number = %s LIMIT 1", (phone,))
        cust_id = int(((await cursor.fetchone()) or {}).get("id") or 0)

        for _try in range(10):
            await cursor.execute("SELECT round_pos FROM sales_round WHERE id = 1")
            r = await cursor.fetchone()
            prev = int((r or {}).get("round_pos")
                       if (r or {}).get("round_pos") is not None else -1)
            nxt = (prev + 1) % len(POLL_ORDER)
            await cursor.execute(
                "UPDATE sales_round SET round_pos=%s, last_sales_name=%s, "
                "last_customer_id=%s, update_time=NOW() WHERE id=1 AND round_pos=%s",
                (nxt, POLL_ORDER[nxt], cust_id, prev))
            if cursor.rowcount == 1:
                print(f"[轮询] 官网客户 {phone} 发来消息 → 轮次 {prev} → {nxt}（{POLL_ORDER[nxt]}）")
                return
            # 被并发抢先 → 重读重算

        # 推进失败 → 把幂等标记撤掉，下次还能再试
        await cursor.execute(
            "DELETE FROM website_lead_advanced WHERE phone_number = %s", (phone,))
        print(f"[轮询] {phone} 推进失败（并发冲突，已回滚标记）")
    except Exception as e:
        print(f"[轮询] 推进异常（忽略，不影响主流程）: {e}")


# Phase 25 · CP6i：消息入库辅助拆到 message_ingest_helpers。
from common_func.message_ingest_helpers import (  # noqa: E402,F401
    _mirror_to_conversations,
    _auto_capture_contact,
    _trigger_profile_analyze,
    _kick_profile_analyze,
)


# ==================== 引用消息解析 ====================
# n8n 只把 UltraMsg 的 quotedMsg.id 存进 quoted_text，CRM 拿到的是一串 id。
# 而被引用的那条如果是我们自己发的图片/文件，UltraMsg 还会再回显一条 S3 记录；
# 这条回显记录经常先被去重逻辑删掉，按 id 就查不到了 → 引用条只剩 id / 空白。
# 所以这里统一做三级解析：
#   ① 按 msgid 直接查；
#   ② 查到的是「回显记录」（S3、无后缀、无文件名）→ 在附近找真正那条带文件名的；
#   ③ 按 id 完全查不到（回显已被删）→ 按回复时间往前找最近一条我方媒体。


# ==================== 轮询名单（官网流转 + 新客户推进共用） ====================
POLL_ORDER = ['elian', 'ethan', 'johnny', 'flori', 'elian', 'ethan', 'johnny',
              'elian', 'ethan', 'elian']
POLL_NAME_MAP = {
    'elian.zhu': 'elian', 'elian': 'elian', 'Elian': 'elian',
    'ethan.dai': 'ethan', 'ethan': 'ethan', 'Ethan': 'ethan',
    'johnny': 'johnny', 'Johnny': 'johnny',
    'flori.fan': 'flori', 'flori': 'flori', 'Flori': 'flori',
}


# Phase 25 · CP6o：customers 同步拆到 customer_sync，保留兼容导出。
from common_func.customer_sync import (  # noqa: E402,F401
    sync_to_customers,
    update_client_business_card,
)


# Phase 25 · CP6：manage_clue 操作拆到 clue_data，保留兼容导出。
from common_func.clue_data import (  # noqa: E402,F401
    insert_manage_clue,
    query_manage_clue,
    update_clue,
)


# Phase 25 · CP6c：customers 查询/更新拆到 customer_data，保留兼容导出。
from common_func.customer_data import (  # noqa: E402,F401
    query_customers,
    update_customer,
    query_public_customers,
    update_public_customer,
)


# Phase 25 · CP6b：business 商机操作拆到 business_data，保留兼容导出。
from common_func.business_data import (  # noqa: E402,F401
    insert_business,
    query_business,
    update_business,
    delete_business,
)


# ==================== 公海客户模块 ====================


# Phase 25 · CP6k：主入库实现已抽到 message_ingest；此处覆盖旧定义，保留原导入路径。
from common_func.message_ingest import save_to_mysql_async  # noqa: E402,F811
