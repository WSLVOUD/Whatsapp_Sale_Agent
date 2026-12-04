"""跟进系统业务编排（Phase 7 · Batch 5）。

从 api/follow_system.py 迁出；router 只保留参数接收与响应。
"""
from services.customer_admin_service import CustomerAdminService as _CustomerAdmin
from services.thanks_service import (  # noqa: F401
    send_deal_thanks, maybe_send_deal_thanks,
)
from services.kickoff_service import kickoff_async
from services.websocket_manager import manager
import asyncio
import aiohttp
import json
import re
from dotenv import load_dotenv
import os
import requests
import shutil
from pathlib import Path
import uuid
from time import time
from typing import Optional
import base64
import hmac
import hashlib
from datetime import datetime, timedelta
from dbmysql.pmodels import NewChatNotification, NewCustomerNotification, SetStateRequest, CustomerStarsUpdate, UpdateCustomerInfoRequest
from config.settings import load_settings

_S = load_settings()

# ===== Phase 25 · CP7v：CRM/跟进门面拆到 follow_data_access =====
from services.follow_data_access import (  # noqa: F401
    get_client_by_phone,
    get_customer_by_sales,
    update_state_by_phone,
    get_highseas_by_phone,
    insert_highseas,
    update_pushname_by_phone,
    get_sales_by_phone,
    insert_sales_record,
    update_stars_by_phone,
    update_customer_info,
    get_company_research,
    set_ai_state,
    get_ai_state,
    insert_customer_record,
    get_customer_state,
    get_customer_thanks_info,
    mark_thanks_sent,
    set_post_deal_stage,
    set_takeover,
    clear_takeover,
    get_user_info_by_phone,
    get_followup_flags,
    set_followup_state,
    is_followup_enabled,
    set_profile_confirmed,
    get_agent_mode,
    set_agent_mode,
    get_pinned,
    set_pinned,
)

# ============ Token 认证工具 ============









from services.follow_state_api import impl_set_state  # noqa: F401


# 感谢信内置兜底文案：服务器没上传 docs/thank_you_letter.txt 时用它，
# 避免「模板文件缺失 → 整条发送静默失败」。




#只读取电话
from services.follow_customer_ops import (  # noqa: F401
    impl_get_customer,
    impl_update_pushname,
    impl_read_owner,
    mark_human_sent,
)


from services.follow_manual_send import impl_manual_send  # noqa: F401


from services.follow_ai_state import (  # noqa: F401
    impl_read_ai_state,
    impl_write_ai_state,
)


# ===== 跟踪反馈 AI（画像确认 → 点亮开关）=====

from services.follow_followup_state import (  # noqa: F401
    impl_read_followup_state,
    impl_confirm_profile,
    impl_read_pin,
    impl_write_pin,
)


# ==================== 开启跟踪反馈时：清旧计划 + 重新生成 ====================

from services.follow_followup_toggle import (  # noqa: F401
    _reset_followup_plan,
    _regenerate_followup,
    _on_followup_enabled,
    impl_write_followup_state,
)


from services.follow_customer_create import (  # noqa: F401
    _disable_ai_for,
    _force_ai_on,
    impl_create_customer,
)

from services.follow_customer_misc import (  # noqa: F401
    impl_set_stars,
    impl_get_mike,
    impl_take_over_customer,
    impl_get_highseas,
    impl_contact_history,
    impl_process_expireds,
)


from services.follow_text2img import impl_text2img  # noqa: F401


# 配置
NGINX_VIDEO_DIR = "/opt/nginx/video"
BASE_URL = _S.media.video_public_base

# 确保目录存在
os.makedirs(NGINX_VIDEO_DIR, exist_ok=True)

from services.follow_media import (  # noqa: F401
    get_file_type_by_extension,
    _SvcResponse,
    _send_media_via_service,
    _insert_sent_file_row,
    _save_sent_file_to_db,
    _recipient_from_internal_token,
)


from services.follow_upload import impl_send_file  # noqa: F401

# ============ WebSocket 在线状态接口 ============

from services.follow_notify import (  # noqa: F401
    impl_is_online,
    impl_verify_token_endpoint,
    impl_notify_new_msg,
    impl_notify_new_customer,
    impl_create_alert,
)


_VOICE_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS voice_transcripts (
  url        VARCHAR(255) NOT NULL,
  phone_number VARCHAR(64) DEFAULT '',
  text       TEXT,
  provider   VARCHAR(32) DEFAULT '',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (url)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


from services.follow_voice import (  # noqa: F401
    _asr_provider,
    _transcribe_sync,
    impl_voice_to_text,
    impl_get_media_file_name,
    impl_set_media_file_name,
)


# ============ 客户信息编辑接口 ============

# ============ 客户公司背景调研（Tavily） ============

from services.follow_company import (  # noqa: F401
    PLACEHOLDER_COMPANIES,
    FREE_MAIL_DOMAINS,
    _clean_company,
    _domain_from_email,
    extract_company_from_user_info,
)


from services.follow_customer_api import (  # noqa: F401
    impl_update_client_info_endpoint,
    impl_read_company_research,
    impl_run_company_research,
)


async def impl_purge_plans_api(force: int = 0):
    """
    手动清理废弃的跟进计划步骤（只删 superseded / cancelled）。
    定时器每 7 天会自动清一次，这个接口用于想立刻清的时候。
    """
    from services.followup_plan_service import purge_stale_plan_steps
    result = await purge_stale_plan_steps(force=bool(force))
    return {"state": "success", **result}


async def impl_record_first_contact_api(
    phone: str = "",
    recipient: str = "",
    source: str = "whatsapp",
):
    """客户第一条消息进来就记建联（不管 AI 有没有参与），INSERT IGNORE 只记一次"""
    from agent_runtime import _record_first_contact
    await _record_first_contact(phone, recipient=recipient or None, source=source)
    return {"state": "success", "phone": phone, "recipient": recipient}


# ===== 三个 Agent 的互斥开关（turing / followup / post_deal）=====

from services.follow_agent_mode import (  # noqa: F401
    impl_read_agent_mode,
    impl_write_agent_mode,
)


# 内部调用兼容（原 read_owner 路由函数）
read_owner = impl_read_owner


# ---- Phase 10：媒体 URL / 上传内容安全 ----
from services.follow_url_utils import (  # noqa: F401
    _is_public_http_url,
    _sniff_file_type,
)
