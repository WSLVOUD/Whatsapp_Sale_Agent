from fastapi import APIRouter, HTTPException, Query
from typing import Optional
import aiomysql
import requests
from common_func.client_data import get_db_connection, query_client_by_phone, dbchat_history, get_sales_by_conversation, update_sales_info, get_country_by_phone, update_client_business_card, query_card_by_phone, insert_NewClient, set_client_emoji, set_ai_state, get_ai_state, sync_to_customers, canonical_recipient
from common_func.takeover import is_taken_over as _is_taken_over
from common_func.takeover import set_takeover as _set_takeover
from common_func.takeover import clear_takeover as _clear_takeover
from common_func.takeover import REASON_HUMAN_INITIATED as _REASON_HUMAN
from common_func import gate_stats as _gate_stats
from common_func.ai_switch_emoji import classify as classify_handshake
import json
import os
import re
import urllib.parse
import asyncio
from pydantic import BaseModel
user_router = APIRouter(
    prefix="/client",  # 接口前缀，最终接口路径是 /user/info
    tags=["用户相关接口"],
    responses={404: {"description": "Not found"}},
)



def _to_ai_state(value, default: int = 1) -> int:
    """把库里可能为 NULL / 字符串 / 布尔的 ai_state 统一成 0/1。

    缺失按 1（默认接入）——与 get_ai_state / /client/card 的约定保持一致；
    返回 None 会让 n8n 的 IF 节点在 strict 模式下把 null 当成"判空/类型错误"，
    客户就被误判成没接入 AI。
    """
    if value is None or value == "":
        return default
    try:
        return 1 if int(value) else 0
    except (TypeError, ValueError):
        return default


@user_router.get('/info')
async def get_user_and_project_info(
    phone: str = Query(..., description="用户手机号，必填"),
    recipient: Optional[str] = Query(None, description="业务账号"),
) -> dict:
    """
    获取指定手机号对应的user_info和project_info(只返回最新的)
    
    Args:
        phone: 用户手机号
        
    Returns:
        包含user_info和project_info的字典，字段值为None时返回空字符串；无记录时返回空字符串
    """
    result = {
        "user_info": "null",  # 无记录时user_info为空字符串
        "project_info": "null",  # 无记录时project_info为空字符串
        "business_card": None,
        "ai_state": 1,        # 无记录 = 新客户，默认 AI 接入
    }
    try:
        #这里查了client_info表
        record_info = await query_client_by_phone(phone_number=phone)
        record_card = await query_card_by_phone(phone_number=phone)
        if record_card:
            # 老代码在这里就先取 record_card["business_card"]，新客户（new_client
            # 里还没有这行）会直接 TypeError，整个接口退化成 {"status": "fail"}——
            # 响应里没有 ai_state，n8n 的「名片为空」节点拿到的就是 undefined。
            # 必须先判空再取值，并保证 ai_state 字段永远存在。
            info = record_info or {}
            result = {
                "user_info": info.get("user_info") or "has not been recorded yet",
                "project_info": info.get("project_info") or "has not been recorded yet",
                "business_card": record_card.get("business_card"),
                "ai_state": _to_ai_state(record_card.get("ai_state")),
            }
        if recipient:
            result["ai_state"] = await get_ai_state(phone, recipient)

        return result
    except Exception as e:
        # 不再返回缺字段的 payload：ai_state 缺失会让 n8n 的严格比较判空/报错，
        # 客户就被当成"没接入 AI"而静默不回复。
        print(f"[info] 查询失败 phone={phone} recipient={recipient}: {e}")
        result["error"] = str(e)
        return result


# ==================== 名字归一 ====================
# WhatsApp 的 pushname 不一定是人名：很多客户把资料名写成公司名
# （"Interesting Research Dynamics"）、店铺名、甚至一串手机号。
# 直接当「姓名」显示就会变成"客户姓名是公司名"的怪现象。
_COMPANY_KW = (
    "ltd", "limited", "llc", "inc", "inc.", "corp", "corporation", "co.", "company",
    "group", "holdings", "trading", "enterprise", "enterprises", "solutions",
    "technolog", "system", "systems", "industr", "international", "ministr",
    "church", "dynamics", "ventures", "services", "supplies", "supply",
    "equipment", "studio", "agency", "consulting", "consult", "traders",
    "import", "export", "factory", "workshop", "store", "shop", "center",
    "centre", "institute", "academy", "university", "school", "foundation",
    "\u516c\u53f8", "\u96c6\u56e2", "\u6709\u9650", "\u79d1\u6280", "\u5b9e\u4e1a",
    "\u8d38\u6613", "\u7535\u5b50", "\u5546\u884c", "\u5de5\u5382", "\u5de5\u4f5c\u5ba4",
)


def split_person_company(raw):
    """
    把 pushname 拆成 (人名, 公司名)。
    判断不了的（像人名）只返回人名；明显是公司的只返回公司名，人名留空。
    """
    name = (raw or "").strip()
    if not name:
        return None, None

    low = name.lower()

    # 纯数字 / 手机号 / 纯符号 → 什么都不是
    digits = sum(ch.isdigit() for ch in name)
    if not any(ch.isalpha() or "\u4e00" <= ch <= "\u9fff" for ch in name):
        return None, None
    if len(name) > 60 or digits > len(name) * 0.4:
        return None, None

    # 公司特征词 → 当公司
    if any(kw in low for kw in _COMPANY_KW):
        return None, name

    # 还有一类：超过 4 个单词基本不是人名（"Strong Tower Prophetic International Ministries"）
    words = [w for w in name.replace(",", " ").split() if w]
    if len(words) >= 5:
        return None, name

    return name, None


@user_router.get('/basic_info')
async def get_sales_info(
    conversation_id: str = Query(..., description="会话id，必填")
) -> dict:
    """获取指定会话对应的user_info和project_info，并自动同步client表数据"""
    
    phone = conversation_id.split('+')[0]
    
    try:
        # 获取三个表的数据
        record = await get_sales_by_conversation(conversation_id=conversation_id)
        record_mike = await query_client_by_phone(phone_number=phone)
        record_country = await get_country_by_phone(phone_number=phone)
        
        # 初始化结果
        user_info = None
        project_info = None
        country = record_country.get('country')  # record_country只取country字段
        
        # 处理project_info：保持原顺序 record -> record_mike
        if record:
            project_info = record.get("project_info")
            
            # 构建需要更新的数据
            updates = {}
            
            # project_info：如果record为空且record_mike有，则补充
            if (not project_info or project_info == "") and record_mike:
                if record_mike.get("project_info"):
                    mike_project_info = record_mike.get("project_info")
                    updates["project_info"] = json.dumps(mike_project_info, ensure_ascii=False)
                    project_info = updates["project_info"]
            
            # 同步更新到sales表
            if updates:
                await update_sales_info(conversation_id, **updates)
        elif record_mike:
            # sales表没有记录，但有client表记录
            project_info = record_mike.get("project_info")
        
        # 处理user_info：优先顺序 record_country -> record -> record_mike
        # 1. 优先从record_country构建user_info
        _person, _company_from_name = split_person_company(record_country.get("pushname"))
        country_user_info = {
            "name": _person,
            "email": record_country.get("email"),
            "company": record_country.get("company") or _company_from_name,
        }
        # 已登记的客户资料（AI 工具 / 自动抽取 / 人工编辑）补空缺：
        #   name 优先于 WhatsApp 昵称；email / company 同理，只填空缺
        for _src in (record, record_mike):
            _ui = (_src or {}).get("user_info")
            if not _ui:
                continue
            _obj = None
            try:
                _obj = json.loads(_ui) if isinstance(_ui, str) and _ui.strip().startswith("{") else None
            except Exception:
                _obj = None
            if not isinstance(_obj, dict):
                _obj = {}
                if isinstance(_ui, str):
                    for _k in ("name", "email", "company", "website"):
                        _m = re.search(_k + r'\s*[:：]\s*([^,，\n]+)', _ui, re.IGNORECASE)
                        if _m and _m.group(1).strip():
                            _obj[_k] = _m.group(1).strip()
            for _k in ("name", "email", "company"):
                if not country_user_info.get(_k) and _obj.get(_k):
                    country_user_info[_k] = str(_obj[_k]).strip()
            if all(country_user_info.get(_k) for _k in ("name", "email", "company")):
                break

        # 过滤掉空值，如果三个字段都为空则整个user_info为None
        country_user_info = {k: v for k, v in country_user_info.items() if v}
        if country_user_info:
            user_info = json.dumps(country_user_info, ensure_ascii=False)
        
        # 2. 如果record_country构建的为空，从record获取
        if not user_info and record:
            user_info = record.get("user_info")
        
        # 3. 如果record也为空，从record_mike获取
        if not user_info and record_mike:
            user_info = record_mike.get("user_info")
        
        # 返回结果
        return {
            "user_info": user_info if user_info else "未记录用户信息",
            "project_info": project_info if project_info else "未记录项目信息",
            "country": country if country else "未记录国家地区"
        }
        
    except Exception as e:
        print(f"获取用户信息错误: {e}")
        return {"status": "fail", "message": str(e)}
        
async def try_acquire_lock_atomic(phone: str, max_wait_seconds: int = 30, poll_interval: float = 1.0):
    """Phase 27: 上锁 SQL 收敛到 LegacyClientRepository。"""
    from repositories.customer.legacy_client_repository import LegacyClientRepository
    result = await LegacyClientRepository().try_acquire_lock(
        phone, int(os.getenv("LOCK_STALE_SECONDS", "180")))
    if result == "locked":
        return {"state": "success", "message": "上锁成功"}
    if result == "stale":
        print(f"[锁] {phone} 僵尸锁超时，强制接管")
        return {"state": "success", "message": "上锁成功（接管僵尸锁）"}
    return {"state": "timeout", "message": f"等待解锁超时（{max_wait_seconds}秒），请稍后重试"}

async def release_lock_atomic(phone: str) -> bool:
    """Phase 27: 解锁 SQL 收敛到 LegacyClientRepository。"""
    from repositories.customer.legacy_client_repository import LegacyClientRepository
    return await LegacyClientRepository().release_lock(phone)

async def insert_or_update_db_history(
    phone_number: str = Query(..., description="用户手机号，必填"),
    web: str = Query(..., description="网页名，必填"),
    locker: int = Query(..., description="进程锁状态，必填"),
    limit: int = Query(..., description="历史对话长度，必填"),
):
    """
    插入/更新数据库中指定手机号的 chat_history 字段
    locker: 1=上锁, 0=解锁
    """
    
    try:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                # 查询是否存在
                await cursor.execute(
                    "SELECT id, locker FROM client_infos WHERE phone_number = %s LIMIT 1",
                    (phone_number,)
                )
                existing_record = await cursor.fetchone()
                
                # 情况1：记录不存在
                if not existing_record:
                    if locker == 1:  # 上锁操作：插入记录并上锁
                        # 获取聊天记录
                        try:
                            chat = await dbchat_history(userID=phone_number, limit=limit, time=True)
                            chat_history = chat.get('data')
                            if not chat_history or chat_history.strip() == "":
                                return {"status": "fail", "message": f"手机号{phone_number}未获取到有效聊天记录"}
                        except Exception as e:
                            print(f"获取聊天记录失败：{e}")
                            return {"status": "fail", "message": f"获取聊天记录失败：{e}"}
                        
                        # Phase 27：写入收敛到 Repository
                        from repositories.customer.legacy_client_repository import LegacyClientRepository
                        await LegacyClientRepository().insert_history(
                            phone_number, chat_history, web, 1)
                        
                        return {
                            "status": "success",
                            "message": f"已插入手机号{phone_number}的聊天记录并上锁",
                        }
                    else:  # locker == 0，但记录不存在的情况
                        return {
                            "status": "fail",
                            "message": f"手机号{phone_number}不存在，无法执行解锁操作",
                        }
                
                # 情况2：记录存在
                current_lock = existing_record.get('locker', 0)
                
                # 上锁操作：只上锁，不更新聊天记录
                if locker == 1:
                    # 如果已经上锁，等待解锁   这里无论current_lock == 0还是1 都是执行相同逻辑
                    lock_result = await try_acquire_lock_atomic(phone_number)
                    if lock_result["state"] != "success":
                        return lock_result
                    
                    # 上锁成功，不更新聊天记录
                    return {
                        "status": "success",
                        "message": f"手机号{phone_number}上锁成功（未更新聊天记录）",
                        "lock_state": "locked"
                    }
                
                # 解锁操作：先更新聊天记录，再解锁
                elif locker == 0:
                    # 检查锁状态，如果未上锁，直接返回错误
                    if current_lock == 0:
                        return {
                            "status": "fail",
                            "message": f"手机号{phone_number}当前未上锁，无法执行解锁操作",
                        }
                    
                    # 获取聊天记录
                    try:
                        chat = await dbchat_history(userID=phone_number, limit=limit, time=True)
                        chat_history = chat.get('data')
                        if not chat_history or chat_history.strip() == "":
                            return {"status": "fail", "message": f"手机号{phone_number}未获取到有效聊天记录"}
                    except Exception as e:
                        print(f"获取聊天记录失败：{e}")
                        return {"status": "fail", "message": f"获取聊天记录失败：{e}"}
                    
                    # Phase 27：更新收敛到 Repository
                    from repositories.customer.legacy_client_repository import LegacyClientRepository
                    await LegacyClientRepository().update_history(
                        phone_number, chat_history, web)
                    
                    # 释放锁
                    release_success = await release_lock_atomic(phone_number)
                    
                    if release_success:
                        return {
                            "status": "success",
                            "message": f"已更新手机号{phone_number}的聊天记录并解锁",
                        }
                    else:
                        return {
                            "status": "fail",
                            "message": f"更新聊天记录成功，但解锁失败",
                        }
                
                else:
                    return {
                        "status": "fail",
                        "message": "locker参数必须为0或1",
                    }
    
    except aiomysql.Error as e:
        return {"status": "fail", "message": f"数据库操作失败：{str(e)}"}




@user_router.post('/contact')
async def send_contact(
    to: str, 
    contact: str, 
    instance: str, 
    token: str,
    # 可选参数
    number_wa: Optional[str] = None,  # 如果是双向联系人，可以指定对方号码
    time: Optional[str] = None,       # 自定义时间戳
):
    """
    发送联系人卡片消息,专门用于给印尼62客户发送
    
    - **to**: 接收人号码（格式：8613527840476@c.us）
    - **contact**: 要发送的联系人号码（格式：8615818612762@c.us）
    - **instance**: 实例ID（如：instance163251）
    - **token**: API token
    """
    try:
        # Phase 21 §8.3：Provider URL 拼接、凭证解析、Gate 与 HTTP 调用统一由
        # common_func.ultramsg_provider 负责；本函数只做参数与响应适配。
        from common_func import ultramsg_provider as _provider

        result = await asyncio.to_thread(
            _provider.send_contact, to, contact, instance, token, number_wa, time)

        if result["status"] == "denied":
            return {"sent": False, "success": False,
                    "reason": result["reason"]}

        # 检查响应状态
        if not result["sent"]:
            raise HTTPException(
                status_code=result["http_status"] or 502,
                detail=f"UltraMsg API error: {result['response']}"
            )

        # 解析响应
        try:
            #记录发送名片
            await update_client_business_card(phone=to, consultant="crystal.zhang")
            response_data = result["data"] or {"raw_response": result["response"]}
        except Exception:
            response_data = {"raw_response": result["response"]}

        # 返回成功响应
        return {
            "success": True,
            "message": "Contact message sent successfully",
            "data": response_data,
            "request_params": {
                "to": to,
                "contact": contact,
                "instance": instance,
                "timestamp": time if time else "now"
            }
        }
        
    except requests.exceptions.Timeout:
        raise HTTPException(status_code=504, detail="Request timeout")
    except requests.exceptions.RequestException as e:
        raise HTTPException(status_code=500, detail=f"API request failed: {str(e)}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")


@user_router.get('/json_text')
def clean_text_for_json(text):
    """将文本清理为JSON安全的格式"""
    if not isinstance(text, str):
        return text
    
    # 使用json.dumps自动处理所有转义
    # 但注意：它会添加外层引号，需要去掉
    result = json.dumps(text, ensure_ascii=False)[1:-1]
    return {"result": result}


#查new_client接口
@user_router.get('/card')
async def check_card(phone_number: str):
    # 直接用原始会话 ID（@lid / 群 ID 本身就是完整 key），不要再拼 @c.us
    card = await query_card_by_phone(phone_number=phone_number)
    if card:
        # ai_state = 1 → AI 接入；0 → AI 停止
        # 注意：ai_state 缺失时按"接入"处理（fail-open），避免字段异常导致 AI 全线停摆
        ai_on = card.get("ai_state") != 0
        return {
            "ai": "Yes" if ai_on else "No",
            "card": card["business_card"],
            "ai_state": card.get("ai_state")
            }
    #新客户，插入记录
    await insert_NewClient(phone_number=phone_number)

    return {
        "ai": "Yes", 
        "card": "new gay",
        "ai_state": 1
        }


async def _resolve_owner_from_db(phone: str) -> str:
    """反查客户的归属业务员（业务员 → 会话 → 联系人），查不到返回空串。

    闸门的边界只应该是「AI 被关」和「人工接管」；取不到身份属于调用方的数据
    问题，不该直接判死，所以这里先把能补的身份补上。
    """
    if not phone:
        return ""
    try:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                # ① 客户主档：客户归属的唯一权威来源
                await cursor.execute(
                    "SELECT recipient FROM customers WHERE phone_number = %s LIMIT 1",
                    (phone,))
                row = await cursor.fetchone()
                owner = ((row or {}).get("recipient") or "").strip()
                if owner:
                    return canonical_recipient(owner)

                # ② 会话表：客户此前被谁接待过（取最近一条）
                await cursor.execute(
                    "SELECT recipient FROM conversations "
                    "WHERE phone_number = %s AND recipient IS NOT NULL AND recipient <> '' "
                    "ORDER BY time DESC LIMIT 1",
                    (phone,))
                row = await cursor.fetchone()
                owner = ((row or {}).get("recipient") or "").strip()
                if owner:
                    return canonical_recipient(owner)

                # ③ 联系人表：只有唯一归属时才采用，避免多业务员共享时猜错
                await cursor.execute(
                    "SELECT DISTINCT recipient FROM customer_contacts "
                    "WHERE phone_number = %s AND recipient IS NOT NULL AND recipient <> ''",
                    (phone,))
                owners = [((r or {}).get("recipient") or "").strip()
                          for r in (await cursor.fetchall() or [])]
                owners = [o for o in owners if o]
                if len(owners) == 1:
                    return canonical_recipient(owners[0])
    except Exception as e:
        print(f"[can_ai] 归属反查失败（按无主处理）: {e}")
    return ""


@user_router.get('/can_ai')
async def can_ai(phone_number: str = "", recipient: str = "",
                 chat_id: str = "", conversation_id: str = ""):
    """AI 是否允许处理该客户——n8n 调用 AI 前的统一闸门。

    对应实施计划 §5.3 的"AI 是否允许执行"判定，全部满足才 allow：
        1. 客户手机号与 recipient 都明确；
        2. AI 开关为 1（读不到按 0，fail-closed）；
        3. 未被人工接管（读不到按拒绝，fail-closed）。

    边界（只有这几种才允许停下来）：
        ai_state_off / takeover / takeover_unknown / no_identity / no_recipient

    身份可以从多个入口还原（n8n 不同节点传的字段不一样，某些事件还会丢
    body.data.from）：
        phone_number → chat_id → conversation_id 的 "+" 前半段
        recipient    → conversation_id 的 "+" 后半段 → customers/conversations/contacts 反查
    反查补全后仍缺，才算 no_recipient / no_identity，并由 gate_stats 记一笔，
    方便用 /client/ai_stats 发现"真实客户被误拦"。

    返回示例：
        {"allow": true,  "reason": "ok"}
        {"allow": false, "reason": "ai_state_off", "ai_state": 0}
        {"allow": false, "reason": "takeover"}
        {"allow": false, "reason": "no_identity"}
    调用方（n8n）只在 allow=true 时调用 AI；false 时照常入库，不回复。
    """
    # ① 手机号：n8n 传空时用 chat_id / conversation_id 兜
    phone = (phone_number or "").strip() or (chat_id or "").strip()
    if not phone and conversation_id:
        phone = conversation_id.split("+", 1)[0].strip()

    # ② 业务员：n8n 传空时用 conversation_id 兜，再从库里反查
    rec = canonical_recipient(recipient or "")
    if not rec and conversation_id and "+" in conversation_id:
        rec = canonical_recipient(conversation_id.split("+", 1)[1])
    if phone and not rec:
        rec = await _resolve_owner_from_db(phone)
        if rec:
            print(f"[can_ai] 归属反查补全 phone={phone} -> recipient={rec}")

    result = {"allow": False, "reason": "", "phone": phone,
              "recipient": rec}

    def _deny(reason: str, **extra):
        result["reason"] = reason
        result.update(extra)
        _gate_stats.record(reason, phone, rec)
        return result

    if not phone:
        return _deny("no_identity")
    if not rec:
        return _deny("no_recipient")

    state = await get_ai_state(phone, rec)
    if int(state or 0) != 1:
        return _deny("ai_state_off", ai_state=int(state or 0))

    taken = await _is_taken_over(phone, rec)
    if taken is None:
        # 读不到接管状态：不允许放行（§5.6）
        return _deny("takeover_unknown")
    if taken:
        return _deny("takeover")

    result["allow"] = True
    result["reason"] = "ok"
    result["ai_state"] = 1
    _gate_stats.record("ok", phone, rec)
    return result


@user_router.get('/ai_stats')
async def ai_stats():
    """AI 闸门判定统计（只读）：放行/拒绝次数与最近样本。

    用于回答"AI 为什么回了 / 为什么没回"，避免只能靠客户投诉发现误放行。
    """
    return _gate_stats.snapshot()


@user_router.post('/human_initiated')
async def human_initiated(ChatID: str, recipient: str = "", author: str = ""):
    """业务员主动发起对话：关 AI + 写持久化接管标记。

    与 `/client/human` 的区别：
      * `/client/human` 只关 AI（任何"暂停"场景都可能调用）
      * `/human_initiated` 明确表示"这条对话是业务员先发起的"，
        只有这种情况才写 takeover，避免把普通暂停误标成人工接管。

    对应实施计划 §2.3：人工接管与 AI 开关是两个概念，这里同时写、但字段独立。

    必须带 `author`（手机设备 LID）：自动问候/平台群发也走 API，author 为空；
    若不加这道判断，"首条自动消息"会被误判成业务员主动发起，永久停掉该客户 AI。
    """
    if not (author or "").strip():
        return {"state": "skipped", "reason": "no_author",
                "message": "缺少 author，无法证明是手机端人工发送"}
    ok = await set_ai_state(phone=ChatID, enabled=0, recipient=recipient or None)
    took = False
    if ok and recipient:
        took = await _set_takeover(
            ChatID, recipient, by=recipient, reason=_REASON_HUMAN)
    return {
        "state": "sucess" if ok else "failed",
        "ai_state": 0 if ok else None,
        "takeover": bool(took),
    }


# 定义请求体模型
class AIRequest(BaseModel):
    ChatID: str
    name: str
    type: str
    content: Optional[str] = None
    media: Optional[str] = None
    instance: str
    token: str

# WhatsApp 实例 -> 业务员（CRM 的 recipient）
# 与 agents_tools/sale_tool.py 里的 CASE_VIDEO_ACCOUNTS 保持一致
INSTANCE_TO_RECIPIENT = {
    "instance165793": "elian.zhu",
    "instance180338": "johnny",
    "instance186910": "flori.fan",
    "instance163251": "ethan.dai",
    # IFP 专用账号（sam）
    "instance195048": "sam",
}

# Phase 27：测试环境不得默认回落生产地址。
def _is_test_env() -> bool:
    return (os.getenv("APP_ENV") or "").strip().lower() in ("test", "p1test")


def _default_n8n_ai_base() -> str:
    return "http://127.0.0.1:5679" if _is_test_env() else "http://81.70.25.72:5678"


def _default_crm_base() -> str:
    return "http://127.0.0.1:6103" if _is_test_env() else "http://127.0.0.1:6003"


def ai_webhook_url(instance: str) -> str:
    """按账号返回 n8n AI webhook；测试环境默认 5679。"""
    base = (os.getenv("N8N_AI_BASE_URL") or _default_n8n_ai_base()).rstrip("/")
    path = "/webhook/sam_ai" if instance == "instance195048" else "/webhook/ai"
    return base + path

# CRM 服务地址（新客户通知前端刷新列表用）
CRM_BASE_URL = (os.getenv("FOLLOWER_BASE_URL") or _default_crm_base()).rstrip("/")


def notify_crm_new_customer(phone: str, recipient: str):
    """通知 CRM 前端有新客户（失败不影响主流程，同步执行，走线程池）"""
    try:
        requests.post(
            f"{CRM_BASE_URL}/follower/notify_new_customer",
            json={
                "phone": phone,
                "recipient": recipient,
                "conversation_id": f"{phone}+{recipient}",
            },
            timeout=3,
        )
    except Exception as e:
        print(f"通知CRM失败: {e}")

# ===== 重复 webhook 拦截 =====
# UltraMsg 偶尔会把同一条消息的 webhook 投递 2~3 次（n8n 里能看到同一秒多次执行），
# 结果是 AI 被叫起来好几次、客户收到重复回复。
# 这里按「同一个客户 + 同样内容 + 同样类型」在 8 秒内只放行一次。
_AI_DEDUPE = {}
_AI_DEDUPE_WINDOW = 8.0


# ==================== 客户归属：只有主负责人能用 AI 自动回复 ====================
# 背景：官网表单同一个手机号可以提交多次，每次都生成新的 service code 并挑一个新业务员，
#      于是同一客户会给两个业务员的 WhatsApp 发消息。
# 规则：客户的主负责人（customers.recipient）才能触发 AI 自动回复；
#      其它业务员收到消息时不再自动回答，而是给主负责人写一条 AI 提醒。

_SALES_BASE = {
    "elian.zhu": "elian", "elian": "elian",
    "ethan.dai": "ethan", "ethan": "ethan",
    "johnny": "johnny",
    "flori.fan": "flori", "flori": "flori",
    "sam": "sam",
}


def _sales_base(name: str) -> str:
    """'ethan.dai' / 'Ethan Dai' / 'ethan' → 'ethan'，用于比较是不是同一个人"""
    v = (name or "").strip().lower().replace("@isemc.com", "")
    if v in _SALES_BASE:
        return _SALES_BASE[v]
    v = v.replace(".", " ").replace("_", " ").strip()
    return v.split()[0] if v.split() else ""


async def _get_customer_owner(phone: str) -> str:
    """读客户主负责人（customers.recipient）；查不到返回空串"""
    try:
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT recipient FROM customers WHERE phone_number = %s LIMIT 1", (phone,))
                row = await cursor.fetchone()
                return ((row or {}).get("recipient") or "").strip()
    except Exception as e:
        print(f"[归属] 查询失败（按无主处理）: {e}")
        return ""


def _alert_owner(phone: str, owner: str, arrived_by: str) -> None:
    """给主负责人写一条 AI 提醒：客户又在别的号上提交了一次"""
    try:
        requests.post(
            f"{CRM_BASE_URL}/follower/alert",
            params={
                "phone": phone,
                "recipient": owner,
                "question": f"客户又在 {arrived_by} 的号码上发起了新咨询（官网重复提交），请尽快回复",
                "reason": "重复分配：该客户已归你负责",
            },
            timeout=3,
        )
    except Exception as e:
        print(f"[归属] 提醒主负责人失败（忽略）: {e}")


def _is_dup_ai_call(request) -> bool:
    import hashlib
    import time
    key = (request.instance, request.ChatID, hashlib.md5(
        f"{request.type}|{request.content}|{request.media}".encode("utf-8")).hexdigest())
    now = time.time()
    prev = _AI_DEDUPE.get(key, 0)
    if now - prev < _AI_DEDUPE_WINDOW:
        return True
    _AI_DEDUPE[key] = now
    if len(_AI_DEDUPE) > 3000:
        for k in [k for k, v in _AI_DEDUPE.items() if now - v > 120]:
            _AI_DEDUPE.pop(k, None)
    return False


@user_router.post('/ai')
async def call_ai(request: AIRequest):
    # 重复投递直接丢掉，别再叫一次 AI
    try:
        if _is_dup_ai_call(request):
            print(f"[AI] 重复 webhook 已跳过 {request.ChatID} type={request.type}")
            return {"state": "重复消息，已跳过"}
    except Exception as _de:
        print(f"[AI] 去重检查失败（忽略）: {_de}")

    # 最后一层保险：即使有人绕过 n8n 直接调这个接口，也必须过闸门
    try:
        _rec0 = INSTANCE_TO_RECIPIENT.get(request.instance, "")
        if _rec0:
            _decision = await can_ai(
                phone_number=request.ChatID, recipient=_rec0)
            if not _decision.get("allow"):
                print(f"[AI] 闸门拒绝 {request.ChatID}: {_decision.get('reason')}")
                return {"state": "skipped", "reason": _decision.get("reason")}
    except Exception as _ge:
        print(f"[AI] 闸门检查失败（拒绝）: {_ge}")
        return {"state": "skipped", "reason": "gate_error"}

    # 普通业务员走公共 AI 流程；sam 走他自己的 IFP AI 流程
    url = ai_webhook_url(request.instance)

    # 使用 model_dump() 方法
    data = request.model_dump()
    data["recipient"] = INSTANCE_TO_RECIPIENT.get(request.instance, "")

    # ===== 新客户自动进入 CRM =====
    # 客户第一次由 AI 接待时，往 customers 表建一条记录，否则 CRM 客户列表里看不到他
    try:
        target_recipient = INSTANCE_TO_RECIPIENT.get(request.instance)

        if target_recipient and request.ChatID:
            status = await sync_to_customers(
                phone=request.ChatID,
                recipient=target_recipient,
                country=None,
                # 注意：request.name 是业务员名字（n8n 节点里写死的 "Ethan"/"Johnny" 等），
                # 绝不能当成客户昵称写进 customers.pushname，否则客户列表会显示成业务员的名字。
                # 客户昵称由 n8n 的「更新姓名」节点或 CRM 改名来维护。
                pushname=None,
            )
            if status in ('created', 'linked'):
                await asyncio.to_thread(
                    notify_crm_new_customer, request.ChatID, target_recipient
                )
    except Exception as e:
        print(f"同步客户到CRM失败(已忽略): {e}")

    # ===== 共享客户：次业务员也允许 AI 自动回复 =====
    # 旧客户重新拿服务码后被分给另一个业务员时，客户会直接发到新业务员的号码。
    # 以前这里会直接 return，导致新业务员永远不回复；现在改为：
    #   · 主负责人保留在 customers.recipient，不抢归属
    #   · 次业务员照常走 AI，按自己的 ai_state 独立判断
    #   · 给主负责人留一条提醒，但不阻断回复
    try:
        target_recipient = INSTANCE_TO_RECIPIENT.get(request.instance, "")
        if target_recipient and request.ChatID:
            owner = await _get_customer_owner(request.ChatID)
            if owner and _sales_base(owner) and _sales_base(owner) != _sales_base(target_recipient):
                print(f"[归属] {request.ChatID} 主归属 {owner}，"
                      f"本次来自 {target_recipient}，允许次业务员 AI 回复")
                await asyncio.to_thread(
                    _alert_owner, request.ChatID, owner, target_recipient)
    except Exception as e:
        print(f"[归属] 检查失败（按正常流程走）: {e}")

    try:

        # 在请求体中传递参数
        # 放到线程池执行 + 5 秒超时：避免一个慢请求把整个事件循环堵住
        response = await asyncio.to_thread(
            requests.post, url, json=data, timeout=5
        )

        if response.status_code == 200:
            return {"state": "触发成功"}
        else:
            return {"state": "触发失败"}
    except requests.exceptions.RequestException as e:
        return {"state": "请求失败"}

@user_router.post('/human')
async def stop_ai(ChatID: str, recipient: Optional[str] = None):
    # 直接用原始会话 ID，避免 @lid / 群 ID 被拼成 xxx@lid@c.us 落到脏记录上
    # 只设置 ai_state=0 暂停 AI，不再改 business_card（business_card 仅保留"分给哪个业务员"的语义）
    if not await set_ai_state(phone=ChatID, enabled=0, recipient=recipient):
        return {"state": "failed", "message": "暂停 AI 失败，请检查客户和业务账号归属"}
    return {"state": "success", "message": "已暂停ai自动回复"}


# ===== 表情开关 =====
# 业务员在 WhatsApp 里发 1 个 🤝        → 暂停 AI
# 业务员在 WhatsApp 里发 2 个连续 🤝（🤝🤝）→ 恢复 AI
STOP_EMOJI = "🤝"
RESUME_EMOJI = "🤝🤝"

# 判定规则只有一份，放在 common_func/ai_switch_emoji.py：
# 整条消息只有 1 个 🤝 → 暂停；2 个及以上 → 恢复；夹带其它文字 → 忽略。


async def _save_emoji_message(phone: str, text: str, recipient: str):
    """
    把业务员发出的暗号表情也写进聊天记录
    原因：n8n 的「判断表情」为真时会直接调这里，不会再走"存储销售聊天信息"节点，
         所以这条消息默认不会进数据库，CRM 聊天框里就看不到
    失败不影响主流程
    """
    try:
        recipient = canonical_recipient(recipient)
        if not recipient:
            raise ValueError("recipient 不能为空")
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "INSERT INTO conversations (phone_number, chat, role, time, recipient, origin) "
                    "VALUES (%s, %s, 'ai', NOW(), %s, 'human')",
                    (phone, f"ai: {str(text or '').strip()}", recipient)
                )
                await cursor.execute(
                    "INSERT IGNORE INTO customer_contacts (phone_number, recipient) "
                    "VALUES (%s, %s)",
                    (phone, recipient),
                )
                await connection.commit()
                print(f"[表情开关] 已写入聊天记录: {phone} <- {text!r}")
    except Exception as e:
        print(f"[表情开关] 写入聊天记录失败: {e}")


@user_router.post('/resume')
async def resume_ai(ChatID: str, recipient: Optional[str] = None):
    """恢复 AI 自动回复 —— 这是业务员的明确操作，同时解除人工接管。

    实施计划 §2.3：接管状态只能由业务员明确操作解除。开启 AI 就是该操作。
    不解除的话会出现「界面显示已接入、AI 实际不回复」。
    """
    if not await set_ai_state(phone=ChatID, enabled=1, recipient=recipient):
        return {"state": "failed", "message": "恢复 AI 失败"}
    cleared = False
    if recipient:
        cleared = await _clear_takeover(ChatID, recipient)
    return {"state": "sucess", "message": "已恢复ai自动回复",
            "takeover_cleared": bool(cleared)}


async def _notify_6003_ai_state(phone: str, enabled: int, recipient: str):
    """
    表情开关只改了 ai_state；暂停/恢复还有副作用（冻结/恢复计划步骤、切换后发第一条）
    这些逻辑在 6003 的 /follower/ai_state 里，这里顺手调一次，让两边行为一致。
    失败不影响主流程（表情本身已经生效）。
    """
    try:
        import aiohttp
        url = f"{CRM_BASE_URL}/follower/ai_state"
        params = {"phone": phone, "enabled": enabled, "recipient": recipient or ""}
        async with aiohttp.ClientSession() as session:
            async with session.post(url, params=params,
                                    timeout=aiohttp.ClientTimeout(total=3)) as r:
                if r.status != 200:
                    print(f"[表情开关] 6003 同步返回 {r.status}")
    except Exception as e:
        print(f"[表情开关] 6003 同步失败（忽略）: {type(e).__name__}: {e}")


@user_router.post('/emoji')
async def emoji_switch(ChatID: str, recipient: str, text: str = ""):
    """
    根据业务员发出的握手表情切换 AI 开关（判定规则见 common_func.ai_switch_emoji）
      · 整条消息只有 1 个 🤝        → 暂停 AI
      · 整条消息有 2 个或更多 🤝     → 恢复 AI
    夹带其它文字的消息不算暗号，返回 ignored。
    """
    recipient = canonical_recipient(recipient)
    if not recipient:
        return {"state": "failed", "message": "recipient 不能为空"}

    action = classify_handshake(text)
    if action is None:
        return {"state": "ignored", "message": "没有匹配的表情，忽略"}

    if action == "resume":
        if not await set_ai_state(phone=ChatID, enabled=1, recipient=recipient):
            return {"state": "failed", "message": "恢复 AI 失败，请检查客户和业务账号归属"}
        # 业务员明确恢复 AI → 同时解除人工接管，否则闸门仍会拦
        await _clear_takeover(ChatID, recipient)
        await _save_emoji_message(ChatID, text, recipient)
        await _notify_6003_ai_state(ChatID, 1, recipient)
        print(f"[表情开关] {ChatID} 收到 {RESUME_EMOJI} → 恢复 AI")
        return {"state": "sucess", "action": "resume", "ai_state": 1}

    if not await set_ai_state(phone=ChatID, enabled=0, recipient=recipient):
        return {"state": "failed", "message": "暂停 AI 失败，请检查客户和业务账号归属"}
    await _save_emoji_message(ChatID, text, recipient)
    await _notify_6003_ai_state(ChatID, 0, recipient)
    print(f"[表情开关] {ChatID} 收到 {STOP_EMOJI} → 暂停 AI")
    return {"state": "sucess", "action": "pause", "ai_state": 0}
