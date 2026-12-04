
import pathlib
import requests
import asyncio
import aiomysql
try:
    import config as _config
    _local = pathlib.Path(__file__).resolve().parents[1] / "config"
    if _local.is_dir() and str(_local) not in _config.__path__:
        _config.__path__.insert(0, str(_local))
except Exception:
    pass
from config.settings import load_settings
_S = load_settings()
from agents import function_tool
from typing import Optional
from dbmysql.caozuo import get_case_video_rows, create_case_video_task, mark_case_video_state
import os
from dotenv import load_dotenv
from time import time
import re
import aiofiles
import aiohttp
from datetime import date
import json

# ===== Phase 6 · Batch 2：Agent 不再直接访问 CRM 数据库 =====
# 读取优先走 CRM Client；写入暂由 AgentCrmService 统一委托（行为不变）。
from services.agent_crm_service import AgentCrmService as _AgentCrmService
from agents_tools.customer_tools import (  # noqa: F401
    get_client_by_phone,
    query_customers,
    get_card,
    update_client_info,
    update_client_business_card,
    update_client_images_by_phone,
    _norm_product_type,
    _product_type_matches,
)



api_key = _S.research.ark_api_key

from agents_tools.sale_actions import (  # noqa: F401
    update_info,
    text2img,
    hand_off,
)


from agents_tools.knowledge_tools import (  # noqa: F401
    read_maintance,
    read_activate,
    read_force_order,
)
from agents_tools.video_tools import (  # noqa: F401
    send_case_video,
    _send_case_video_bg,
    pop_match_type,
    pop_local_videos,
    case_video_already_sent,
    send_case_video_direct,
)
from agents_tools.brochure_resolver import (  # noqa: F401
    _compact,
    resolve_brochure,
)
from agents_tools.brochure_tools import send_brochure  # noqa: F401
from agents_tools.pdf_tools import send_ifp_pdf, _resolve_ifp_pdf  # noqa: F401
from agents_tools.product_tools import (  # noqa: F401
    get_controller,
    get_LEDs,
    get_ifp,
    get_LCDs,
)
from agents_tools.alert_tools import (  # noqa: F401
    create_ai_alert,
    get_ai_alerts,
    resolve_ai_alert,
)
from agents_tools.image_tools import (  # noqa: F401
    _account_by_instance,
    send_image_to_customer,
)
from agents_tools.research_tools import search_company  # noqa: F401
from agents_tools.notify_tools import (  # noqa: F401
    notify_human,
    _latest_customer_message,
    ensure_price_alert,
    notify_pdf_sent,
)
from agents_tools.media_record import (  # noqa: F401
    _body_id,
    _fill_sent_doc_filename,
    _schedule_fill_filename,
    _record_outbound_media,
)
from agents_tools.testimonial_tools import (  # noqa: F401
    send_testimonial_video,
    pop_local_testimonial,
    TESTIMONIAL_VIDEO_URL,
    _testimonial_sent,
    LOCAL_TESTIMONIAL_OUTBOX,
)


# ==================== 客户公司背景调研（Tavily 全网搜索） ====================

# =====================================================================================
# 案例视频（LED / LCD）
# 用途：客户确定 LED 或 LCD 后，在询问"应用场景"这一步，把对应类型的案例视频发给客户
# 注意：视频必须放在服务器 /opt/nginx/video/ 下，由 nginx 8080 对外提供公网 URL，
#       UltraMsg 需要自己去下载这个 URL（6003 的静态目录有 IP 白名单，UltraMsg 取不到）
# =====================================================================================
# 案例视频地址
#   生产（默认）：走服务器 nginx 8080 的公网地址
#   本地模拟：.env 里设
#       CASE_VIDEO_LED_URL=http://127.0.0.1:6003/video/LED_Case.mp4
#       CASE_VIDEO_LCD_URL=http://127.0.0.1:6003/video/LCD_Case.mp4
#       地址是本机时，工具只打日志、不调 UltraMsg（模拟发送）
#   想恢复真发：把这两行删掉即可
CASE_VIDEO_URL = {
    "LED": _S.media.case_video_led_url,
    "LCD": _S.media.case_video_lcd_url,
}

# 业务员 -> UltraMsg 账号（与 text2img 里那份配置保持一致）
CASE_VIDEO_ACCOUNTS = {
    "elian.zhu": {"instance_id": "instance165793", "ultramsg_token": _S.whatsapp.token_elian},
    "johnny":    {"instance_id": "instance180338", "ultramsg_token": _S.whatsapp.token_johnny},
    "flori.fan": {"instance_id": "instance186910", "ultramsg_token": _S.whatsapp.token_flori},
    "ethan.dai": {"instance_id": "instance163251", "ultramsg_token": _S.whatsapp.token_ethan},
    # sam 专用账号（instance195048，webhook /sam）
    "sam":       {"instance_id": "instance195048", "ultramsg_token": _S.whatsapp.token_sam},
}

_ifp_pdf_sent = set()   # IFP PDF 去重：同一个客户同一个 PDF 只发一次
_case_video_sent = set()    # 进程内去重：同一个客户同一类型只发一次
_case_video_tasks = set()   # 持有后台任务引用，避免被回收

# 本地模拟发件箱：{ChatID: [{'type': 'LED', 'url': 'http://127.0.0.1:6003/video/...'}]}
# /agents/sales 每次响应后会把它清空并返回给测试页面，页面直接播放视频
LOCAL_VIDEO_OUTBOX = {}

# 这次对话里查的是 LED 还是 LCD（由 get_LEDs / get_LCDs 写入，供案例视频判断类型）
LAST_MATCH_TYPE = {}


# ==================== IFP 产品 PDF 发送（只给 IFP Agent 用）====================
# PDF 放在服务器 /opt/nginx/pdf/ 下，通过 nginx 8080 暴露：
#   环境变量配置的 PDF 地址
# 文件名里不要有空格和 &，上传时按下面这套命名。

IFP_PDF_BASE = _S.media.ifp_pdf_base

# 系列/配件 → PDF 文件名
IFP_PDF_FILES = {
    # 只发 IFP 交互平板三大系列，配件不 PDF
    "T3": "T3_T3C.pdf",
    "T3C": "T3_T3C.pdf",
    "X3": "X3_X3C.pdf",
    "X3C": "X3_X3C.pdf",
    "Y3": "Y3_Y3C.pdf",
    "Y3C": "Y3_Y3C.pdf",
}

# 客户说的话 → 关联到上面的 key（按顺序匹配，先命中先用）
IFP_PDF_KEYWORDS = [
    # 顺序不能乱：先匹配更长更具体的，避免 X3 被 T3 抢走
    (("x3c", "x3"), "X3"),
    (("y3c", "y3"), "Y3"),
    (("t3c", "t3"), "T3"),
]


# ==================== 成交前：产品彩页 PDF（Turing 用）====================
# 本地测试：BROCHURE_LOCAL_DIR 指向本机目录，链接用 http://127.0.0.1:6003/pdf/xxx
# 生产：BROCHURE_BASE 指向 nginx，由环境变量配置

# 本地测试：Windows 开发机上如果项目根有 brochure_upload 目录，就自动用本地模式。
# ⚠️ 只允许 Windows 自动启用：生产是 Linux，根目录里即使有 brochure_upload
#    也绝不能走本地模拟，否则客户根本收不到彩页（只会进内存发件箱）。
BROCHURE_LOCAL_DIR = _S.media.brochure_local_dir
if not BROCHURE_LOCAL_DIR and os.name == "nt":
    _auto_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "brochure_upload")
    if os.path.isdir(_auto_dir):
        BROCHURE_LOCAL_DIR = _auto_dir
        print(f"[彩页] 自动启用本地模式（仅 Windows 开发机）: {BROCHURE_LOCAL_DIR}")
BROCHURE_BASE = _S.media.brochure_base
BROCHURE_LOCAL_BASE = _S.media.brochure_local_base

# 同一客户同一彩页只发一次
_brochure_sent = set()
# 本地测试：把发出去的彩页放进这个发件箱，由 /agents/sales 返回给测试页
LOCAL_BROCHURE_OUTBOX = {}

# 系列/类型 → PDF 文件名
BROCHURE_FILES = {
    # LED
    "TW11-3216": "LED_Indoor_Fixed_TW11_3216_Series_v3.1.pdf",
    "TW11-IR":   "LED_Indoor_Rental_TW11_IR_Series_v2.5.pdf",
    "TW11-OD":   "LED_Outdoor_Fixed_TW11_OD_Series_v2.6.pdf",
    "TW11-OR":   "LED_Outdoor_Rental_TW11_OR_Series_v2.2.pdf",
    "TW21-3216": "LED_Indoor_Fixed_TW21_3216_Series_v2.42.pdf",
    "TW21-IR":   "LED_Indoor_Rental_TW21_IR_Series_v2.9.pdf",
    "TW21-OD":   "LED_Outdoor_Fixed_TW21_OD_Series_v2.pdf",
    "TW21-OR":   "LED_Outdoor_Rental_TW21_OR_Series_v3.6.pdf",
    "TW31-IRH":  "LED_Indoor_Rental_TW31_IRH_Series_v2.7.pdf",
    "TW31-HOD":  "LED_Outdoor_HOD_TW31_HOD_Series_v2.4.pdf",
    "TW31-COB":  "LED_TW31_COB_Series_brochure_v2.9.pdf",
    # LCD / IFP（Turing 用的这套）
    "P":     "LCD_Professional_Monitor_P_Series.pdf",
    "DS-P":  "LCD_Digital_Signage_DS-P_Series.pdf",
    "DS-W":  "LCD_Digital_Signage_DS-W_Series.pdf",
    "IFP":   "IFP_Omni_T65-98_K4_K4C_v2.8.pdf",
    # Video Wall（H 系列，含 H4930LN / HG5510 / HG5518 / HG5530 / HG6530 及 OHL 高亮款）
    "VIDEO-WALL": "LCD_Video_Wall_H_Series.pdf",
    "H":          "LCD_Video_Wall_H_Series.pdf",
    "H-SERIES":   "LCD_Video_Wall_H_Series.pdf",
}

# TW11 按场景选哪份（客户没指定型号时首推 TW11）
_TW11_BY_SCENE = {
    ("indoor", "fixed"):  "TW11-3216",
    ("indoor", "rental"): "TW11-IR",
    ("outdoor", "fixed"): "TW11-OD",
    ("outdoor", "rental"): "TW11-OR",
}


# ==================== 发出去的文档：把真实文件名补回数据库 ====================
# 背景：UltraMsg 发文档时会把文件放到一个**没有扩展名**的 S3 链接上再回调，
#       回调里也没有原始文件名，所以 conversations / chat_history_archive 的
#       filename 一栏是空的 —— CRM 只能显示成一张叫「文件」的卡片，而客户在
#       WhatsApp 里看到的是完整文件名。我们自己发的时候是知道文件名的，补回去即可。
#       只 UPDATE 已有回调记录，不新增行，重复执行也安全。

def pop_local_brochures(chat_id: str) -> list:
    """取出并清空本地发件箱里的彩页"""
    return LOCAL_BROCHURE_OUTBOX.pop(chat_id, [])



# ==================== 客户见证视频（成交后 agent 转介绍环节用）====================
#   生产：/opt/nginx/video/Customer_Partnership_MV.mp4
#   本地：.env 里设
#       TESTIMONIAL_VIDEO_URL=http://127.0.0.1:6003/video/Customer%20Partnership_MV.mp4

