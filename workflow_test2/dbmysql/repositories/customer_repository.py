"""客户域 Repository（Phase 1 迁移中）。

已迁移（B1 只读）：
- get_client_by_phone
- get_card
- get_user_info_by_phone
- get_contact_name

未迁移：写入类与状态类见 REPOSITORY_DESIGN.md（B2/B3）。
"""
import json
import os
import re
from datetime import datetime
from typing import Optional

import aiomysql
from aiomysql import Error

from dbmysql.repositories.base_repository import db

# Phase 15.7：默认使用进程级共享 CrmClient（测试仍可覆盖本模块变量）。
_CRM_CLIENT = None


def _get_crm_client():
    global _CRM_CLIENT
    if _CRM_CLIENT is None:
        from clients.crm_client import get_shared_crm_client
        _CRM_CLIENT = get_shared_crm_client()
    return _CRM_CLIENT


async def get_client_by_phone(phone_number: str):
    """查询 client_infos 的 id/web/images。"""
    try:
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT id, web, images FROM client_infos WHERE phone_number = %s",
                    (phone_number,))
                return await cursor.fetchone()
    except Error as e:
        print(f"查询数据库错误: {e}")
        return None


async def get_card(phone_number: str):
    """查询 new_client.business_card。"""
    try:
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT business_card FROM new_client WHERE phone_number = %s",
                    (phone_number,))
                return await cursor.fetchone()
    except Error:
        return None


async def sync_legacy_state(phone: str):
    """Phase 31：状态汇总回写 new_client（底层实现仍在 caozuo）。"""
    from dbmysql import caozuo
    return await caozuo._sync_legacy_state(phone)


async def get_company_research(phone: str):
    """Phase 31：公司调研读取入口（底层实现仍在 caozuo）。"""
    from dbmysql import caozuo
    return await caozuo.get_company_research(phone)


async def get_user_info_by_phone(phone_number: str):
    """查询 client_infos.user_info / project_info。"""
    try:
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT user_info, project_info FROM client_infos WHERE phone_number = %s",
                    (phone_number,))
                return await cursor.fetchone()
    except Exception as e:
        print(f"查询 client_infos 失败: {e}")
        return None


async def get_contact_name(phone_number: str):
    user_info = ""
    pushname = ""
    try:
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT user_info FROM client_infos WHERE phone_number = %s",
                    (phone_number,))
                row = await cursor.fetchone()
                user_info = (row or {}).get("user_info") or ""

                await cursor.execute(
                    "SELECT pushname FROM customers WHERE phone_number = %s",
                    (phone_number,))
                row2 = await cursor.fetchone()
                pushname = (row2 or {}).get("pushname") or ""
    except Exception as e:
        print(f"查询联系人姓名失败: {e}")
        return "", ""

    if user_info:
        match = re.search(
            r"(?:Customer\s*name|Contact\s*name|Name|姓名|联系人)\s*[:：]\s*([^,\n;|]+)",
            user_info, re.IGNORECASE)
        if match:
            name = match.group(1).strip()
            if name and len(name) <= 60:
                return name, "user_info"

    if pushname:
        return pushname.strip(), "pushname"
    return "", ""


async def query_customers(phone_number: str):
    """查询 customers 的 id/recipient。"""
    async with db() as connection:
        async with connection.cursor(aiomysql.DictCursor) as cursor:
            await cursor.execute(
                "SELECT id, recipient FROM customers WHERE phone_number = %s",
                (phone_number,))
            return await cursor.fetchone()


async def update_client_info(
    phone_number,
    user_info=None,
    project_info=None,
    country=None,
    tool_mode=False
):
    """
    更新客户记录

    Phase 13 · Batch 2：经 6001 `POST /internal/crm/customer_info_batch2`
    （多表同一连接、一次 commit，含客户自报姓名覆盖）。

    :return: (success: bool, message: str) 更新成功返回(True, "success")，失败返回(False, 错误信息)
    """
    try:
        result = await _get_crm_client().update_client_info_batch2(
            phone_number, user_info, project_info, country, tool_mode)
        if not isinstance(result, dict):
            print(f"[crm-write] customer_info_batch2 响应非法: {phone_number}")
            return False, "Database error: invalid crm response"
        if not result.get("ok"):
            reason = str(result.get("reason") or "write_failed")
            print(f"[crm-write] customer_info_batch2 被拒绝: {phone_number} "
                  f"reason={reason}")
            return False, f"Database error: {reason}"
        if result.get("reason") == "no_change":
            return True, "No fields to update"
        print('更新成功')
        return True, "Success"

    except Exception as e:
        error_msg = f"Database error: {str(e)}"
        print(f"更新记录失败: {error_msg}")
        return False, error_msg

async def update_stars_by_phone(
        phone: str, 
        follow_lable: Optional[str] = None, 
        star_rating: Optional[str] = None, 
        remarks: Optional[str] = None,
        recipient: Optional[str] = None):
    """
    根据phone字段修改sales表中对应记录的follow_lable, star_rating, remarks
    同时同步更新customers表中相同客户的对应字段（需要检查负责人一致）
    只更新传入的非None字段

    Phase 13 · Batch 2：经 6001 `POST /internal/crm/customer_stars_batch2`，
    SQL / 参数顺序 / 单连接单 commit 由 6001 repository 保持与原先一致。

    :param phone: 客户手机号（可能带@c.us后缀）
    :param follow_lable: 跟进标签
    :param star_rating: 星级评分
    :param remarks: 备注信息
    :param recipient: 当前操作员（销售员姓名），用于权限校验
    :return: bool - 修改成功返回True，失败返回False
    """
    try:
        result = await _get_crm_client().update_customer_stars(
            phone, follow_lable, star_rating, remarks, recipient)
        if not isinstance(result, dict):
            print(f"[crm-write] customer_stars_batch2 响应非法: {phone}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] customer_stars_batch2 被拒绝: {phone} "
                  f"reason={result.get('reason')}")
            return False
        if recipient:
            print(f"[crm-write] 已更新标签/星级/备注: phone={phone}, "
                  f"recipient={recipient}")
        else:
            print(f"[crm-write] 已更新标签/星级/备注: phone={phone}")
        return True

    except Exception as e:
        print(f"修改数据库失败: {e}")
        return False

async def update_pushname_by_phone(phone: str, pushname: str):
    """
    根据phone字段修改客户姓名（pushname）

    - 主更新：customers 表（客户列表读取的就是这张表）
    - 同步更新：sales 表（一个号码可能有多行，保持一致）

    Phase 13 · Batch 2：经 6001 `POST /internal/crm/customer_pushname_batch2`，
    SQL / 参数顺序 / 单连接单 commit 由 6001 repository 保持与原先一致。

    :return: bool - customers 表修改成功返回True，失败返回False
    """
    try:
        result = await _get_crm_client().update_customer_pushname(phone, pushname)
        if not isinstance(result, dict):
            print(f"[crm-write] customer_pushname_batch2 响应非法: {phone}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] customer_pushname_batch2 被拒绝: {phone} "
                  f"reason={result.get('reason')}")
            return False
        return True

    except Exception as e:
        print(f"修改数据库失败: {e}")
        return False


async def update_client_business_card(phone: str):
    """new_client.business_card = customers.recipient（Phase 13 · Batch 1）。

    经 6001 `POST /internal/crm/new_client_business_card`：6001 侧完成
    customers.recipient 读取（缺省 AiMark）与 new_client 单表写。
    返回是否成功；任何 CRM 调用失败都返回 False，不向上抛。
    """
    try:
        result = await _get_crm_client().set_business_card_recipient(phone)
        if not isinstance(result, dict):
            print(f"[crm-write] business_card 响应非法: {phone}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] business_card 被拒绝: {phone} "
                  f"reason={result.get('reason')}")
            return False
        return True

    except Exception as e:
        # 记录错误日志（建议添加）
        print(f"Error updating client business card: {e}")
        return False

async def insert_customer_record(phone_number: str, recipient: str, pushname: str = None,
                                 state: int = 0, country: str = None):
    """
    往 customers 表插入一条客户记录（CRM 客户列表读的就是这张表）
    已存在则跳过，返回 True/False

    Phase 14：经 6001 `POST /internal/crm/customer_create`（查 + 插同一连接、
    一次 commit；号码补 @c.us 与截断规则在 6001 侧保持）。
    """
    try:
        result = await _get_crm_client().insert_customer_record(
            phone_number, recipient, pushname, state, country)
        if not isinstance(result, dict):
            print(f"[crm-write] customer_create 响应非法: {phone_number}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] customer_create 被拒绝: {phone_number} "
                  f"reason={result.get('reason')}")
            return False
        return True

    except Exception as e:
        print(f"写入customers表失败: {e}")
        return False


async def transfer_customer(phone: str, new_recipient: str, state: int = 0) -> dict:
    """把客户「交接」给新的主业务员（公海挑走 / 换人跟进都用这个）。

    业务规则（已确认）：
      · 新业务员 = 主业务员（customers.recipient / sales.recipient）
      · **不记录次业务员** → customer_contacts 里的旧关系全部清掉
      · 每个人独立的状态表也清掉，只给新业务员留一行，**AI 默认关闭**，
        但客户挂在新业务员名下，所以他在 CRM 里点「接入AI」一定能成功
      · 公海表里的残留记录删掉，防止被第二个人再挑一次
      · 历史聊天记录（chat_history_archive）不动，旧的聊天归属保留

    Phase 13：唯一写实现已统一到 6001 `POST /internal/crm/transfer`，
    本函数只做参数校验与结果整形，不再直接写 6003 的数据库。

    返回每张表的影响行数，方便接口回报。
    """
    phone = (phone or "").strip()
    new_recipient = (new_recipient or "").strip()
    if not phone or not new_recipient:
        return {"ok": False, "error": "phone / recipient 不能为空"}

    result = {"ok": True, "phone": phone, "recipient": new_recipient,
              "state": state, "customers": 0, "sales_deleted": 0, "sales": 0,
              "contacts_deleted": 0, "states_deleted": 0, "states": 0,
              "highseas_deleted": 0}

    try:
        resp = await _get_crm_client().transfer(phone, new_recipient, state)
    except Exception as e:
        print(f"[交接] 调用 6001 失败: {type(e).__name__}: {e}")
        return {"ok": False, "error": str(e)[:200]}

    if not isinstance(resp, dict):
        print("[交接] 6001 返回非 dict")
        return {"ok": False, "error": "invalid crm response"}

    result["ok"] = bool(resp.get("ok"))
    for key in ("customers", "sales_deleted", "sales", "contacts_deleted",
                "states_deleted", "states", "highseas_deleted"):
        try:
            result[key] = int(resp.get(key) or 0)
        except (TypeError, ValueError):
            result[key] = 0

    if not result["ok"]:
        result["error"] = str(resp.get("error") or resp.get("reason")
                              or "transfer failed")[:200]
        print(f"[交接] 6001 拒绝: {result['error']}")
        return result

    print(f"[交接] {phone} → 主业务 {new_recipient} 状态={state} "
          f"（清 sales {result['sales_deleted']}、协同 {result['contacts_deleted']}、"
          f"状态 {result['states_deleted']}、公海 {result['highseas_deleted']}）")
    return result

async def update_state_by_phone(state: int, phone: str, recipient: Optional[str] = None):
    """按业务员更新客户状态。

    Phase 14：经 6001 `POST /internal/crm/customer_state_multi`；
    customers / sales / customer_contact_states 在 6001 同一连接一次 commit。
    `_ensure_customer_contact_states()` 仍保留在本地做建表/补列守卫。
    失败返回 False，不向上抛。
    """
    from dbmysql.state_helpers import _ensure_customer_contact_states  # noqa: F401
    try:
        await _ensure_customer_contact_states()
        result = await _get_crm_client().update_state_by_phone(
            state, phone, recipient)
        if not isinstance(result, dict):
            print(f"[crm-write] customer_state_multi 响应非法: {phone}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] customer_state_multi 被拒绝: {phone} "
                  f"reason={result.get('reason')}")
            return False
        return True
    except Exception as e:
        print(f"[状态] 更新失败: {e}")
        return False

async def set_ai_state(phone: str, enabled: int, recipient: Optional[str] = None):
    """设置 AI 是否接入（Phase 13：经 6001 `POST /internal/crm/ai_state`）。

    enabled: 1 = AI 接入，0 = AI 停止
    返回是否成功；任何 CRM 调用失败都返回 False，不向上抛。
    归属校验 / 老表回写由 6001 侧的同一套 repository 完成。
    """
    try:
        value = 1 if int(enabled) else 0
        client = _get_crm_client()
        result = await client.set_ai_state(phone, recipient or "", value)
        if not isinstance(result, dict):
            print(f"[crm-write] ai_state 响应非法: {phone}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] ai_state 被拒绝: {phone} reason={result.get('reason')}")
            return False
        print(f"AI状态已设置: {phone}/{recipient or ''} -> ai_state={value}")
        return True
    except Exception as e:
        print(f"设置 ai_state 失败（CRM 调用）: {type(e).__name__}: {e}")
        return False

async def get_agent_mode(phone: str, recipient: Optional[str] = None) -> str:
    from dbmysql.state_helpers import _ensure_customer_contact_states, _resolve_recipient  # noqa: F401
    """读 agent_mode，查不到或异常时返回 'turing'"""
    try:
        if not recipient:
            recipient = await _resolve_recipient(phone)
        if recipient:
            await _ensure_customer_contact_states()
            async with db() as connection:
                async with connection.cursor(aiomysql.DictCursor) as cursor:
                    await cursor.execute(
                        "SELECT agent_mode FROM customer_contact_states "
                        "WHERE phone_number=%s "
                        "AND recipient=%s", (phone, recipient))
                    row = await cursor.fetchone()
                    mode = (row or {}).get("agent_mode")
                    if mode in ("turing", "followup", "post_deal", "activation"):
                        return mode
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT agent_mode FROM new_client WHERE phone_number = %s", (phone,))
                row = await cursor.fetchone()
                mode = (row or {}).get("agent_mode") or "turing"
                return mode if mode in ("turing", "followup", "post_deal", "activation") else "turing"
    except Exception as e:
        print(f"查询 agent_mode 失败: {e}")
        return "turing"

async def set_agent_mode(
    phone: str, mode: str, recipient: Optional[str] = None,
):
    from dbmysql.state_helpers import _ensure_customer_contact_states, _resolve_recipient
    """
    设置 agent_mode（互斥）。
    同时把 followup_state 跟着对齐，避免两个字段互相矛盾：
      followup → followup_state=1
      其它     → followup_state=0

    Phase 13：能确定唯一 recipient 时走 6001 `POST /internal/crm/agent_mode`
    （6001 侧同样做值校验、归属校验与老表同步）；
    6001 不支持“无 recipient 时全局更新所有负责人”的旧语义，
    因此解析不到唯一 recipient 时保留原直写分支。
    """
    try:
        if mode not in ("turing", "followup", "post_deal", "activation"):
            print(f"set_agent_mode 拒绝非法值: {mode}")
            return False
        followup = 1 if mode in ("followup", "activation") else 0
        if not recipient:
            recipient = await _resolve_recipient(phone)
        if recipient:
            result = await _get_crm_client().set_agent_mode(phone, recipient, mode)
            if not isinstance(result, dict):
                print(f"[crm-write] agent_mode 响应非法: {phone}/{recipient}")
                return False
            if not result.get("ok"):
                print(f"[crm-write] agent_mode 被拒绝: {phone}/{recipient} "
                      f"reason={result.get('reason')}")
                return False
            print(f"agent_mode 已设置: {phone}/{recipient} -> {mode}")
            return True

        # 无唯一 recipient：兼容语义是全局更新 new_client + 该号码全部状态。
        # Phase25 CP4：改由 6001 执行，6003 不再直接写 CRM 表。
        result = await _get_crm_client().set_agent_mode_global(phone, mode)
        if not isinstance(result, dict) or not result.get("ok"):
            print(f"[crm-write] agent_mode_global 被拒绝: {phone} "
                  f"reason={(result or {}).get('reason') if isinstance(result, dict) else result}")
            return False
        print(f"agent_mode 已设置: {phone} -> {mode} (global, followup_state={followup})")
        return True
    except Exception as e:
        print(f"设置 agent_mode 失败: {e}")
        return False

async def get_ai_state(phone: str, recipient: Optional[str] = None):
    from dbmysql.state_helpers import _ensure_customer_contact_states, _resolve_recipient  # noqa: F401
    """
    查询 AI 是否接入
    返回 1 / 0；查不到记录时返回 1（默认接入）
    """
    try:
        if not recipient:
            recipient = await _resolve_recipient(phone)
        if recipient:
            await _ensure_customer_contact_states()
            async with db() as connection:
                async with connection.cursor(aiomysql.DictCursor) as cursor:
                    await cursor.execute(
                        "SELECT ai_state FROM customer_contact_states "
                        "WHERE phone_number=%s "
                        "AND recipient=%s", (phone, recipient))
                    record = await cursor.fetchone()
                    if record and record.get("ai_state") is not None:
                        return 1 if int(record["ai_state"]) else 0
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT ai_state FROM new_client WHERE phone_number = %s",
                    (phone,)
                )
                record = await cursor.fetchone()
                if not record or record.get('ai_state') is None:
                    return 1
                return 1 if int(record['ai_state']) else 0

    except Exception as e:
        # 实施计划 §5.6：数据库读不到状态时**不允许放行 AI**。
        print(f"查询 ai_state 失败（fail-closed）: {type(e).__name__}: {e}")
        return 0

async def is_taken_over(phone: str, recipient: str) -> Optional[bool]:
    """读取人工接管状态。

    返回 True / False / None（读失败）。
    迁移尚未执行（列不存在）时按 False 处理：该功能还没上线，
    不能因为列缺失把所有 AI 都停掉。
    """
    if not phone or not recipient:
        return False
    try:
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT takeover_by FROM customer_contact_states "
                    "WHERE phone_number=%s AND recipient=%s",
                    (phone, recipient))
                row = await cursor.fetchone()
        if not row:
            return False
        by = row.get("takeover_by") if isinstance(row, dict) else row[0]
        return bool(by)
    except Exception as e:
        text = str(e)
        if "1054" in text or "Unknown column" in text:
            print("[接管] takeover 列不存在（迁移未执行），按未接管处理")
            return False
        print(f"[接管] 读取失败（fail-closed）: {type(e).__name__}: {e}")
        return None

async def get_takeover(phone: str, recipient: str) -> Optional[dict]:
    """读取接管详情。返回 dict（可能为空）、None 表示读失败（1054 视为未接管）。"""
    if not phone or not recipient:
        return {}
    try:
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT takeover_by, takeover_at, takeover_reason "
                    "FROM customer_contact_states "
                    "WHERE phone_number=%s AND recipient=%s",
                    (phone, recipient))
                row = await cursor.fetchone()
        if not row or not row.get("takeover_by"):
            return {}
        at = row.get("takeover_at")
        return {
            "by": row.get("takeover_by"),
            "at": at.strftime("%Y-%m-%d %H:%M:%S") if hasattr(at, "strftime") else at,
            "reason": row.get("takeover_reason") or "",
        }
    except Exception as e:
        text = str(e)
        if "1054" in text or "Unknown column" in text:
            return {}
        print(f"[接管] 读取详情失败: {type(e).__name__}: {e}")
        return None

async def set_takeover(phone: str, recipient: str, by: str = "",
                       reason: str = "manual") -> bool:
    """写入人工接管（Phase 13：经 6001 `POST /internal/crm/takeover`）。

    供 6003 侧的人工发送路径使用；失败返回 False，不向上抛。
    """
    if not phone or not recipient:
        return False
    try:
        client = _get_crm_client()
        result = await client.set_takeover(phone, recipient,
                                           by=by, reason=reason)
        if not isinstance(result, dict):
            print(f"[crm-write] takeover 响应非法: {phone}/{recipient}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] takeover 被拒绝: {phone}/{recipient}")
            return False
        print(f"[接管] 写入 {phone}/{recipient} reason={reason}")
        return True
    except Exception as e:
        print(f"[接管] 写入失败 {phone}/{recipient}: {type(e).__name__}: {e}")
        return False

async def clear_takeover(phone: str, recipient: str) -> bool:
    """解除人工接管（Phase 13：经 6001 `POST /internal/crm/takeover`）。

    业务员明确开启 AI 时调用；失败返回 False，不向上抛。
    """
    if not phone or not recipient:
        return False
    try:
        client = _get_crm_client()
        result = await client.clear_takeover(phone, recipient)
        if not isinstance(result, dict):
            print(f"[crm-write] clear_takeover 响应非法: {phone}/{recipient}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] clear_takeover 被拒绝: {phone}/{recipient}")
            return False
        print(f"[接管] 已解除 {phone}/{recipient}")
        return True
    except Exception as e:
        print(f"[接管] 解除失败 {phone}/{recipient}: {type(e).__name__}: {e}")
        return False


async def get_recipient_by_email(phone_number: str):
    """
    根据phone_number查询email_manage表的字段
    
    Args:
        phone_number: 手机号码
        
    Returns:
        dict: 查询到的记录，如果没有找到则返回None
    """
    
    try:
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:    
                # SQL查询语句
                sql = "SELECT id, recipient FROM email_manage WHERE phone_number = %s"
                
                # 执行查询
                await cursor.execute(sql, (phone_number,))
                
                # 获取查询结果（只返回第一条记录）
                result = await cursor.fetchone()
                
                return result
        
    except Error as e:
        print(f"查询数据库错误: {e}")
        return None

async def get_sales_by_phone(phone_number: str):
    """
    根据phone_number查询sales表的所有字段
    
    Args:
        phone_number: 手机号码
        
    Returns:
        dict: 查询到的记录，如果没有找到则返回None
    """
    
    try:
        # 获取数据库连接
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
        
                # 注意：sales 表里没有 order_args 这一列（那是邮件模块遗留字段），
                # 原来查它会直接抛 1054，导致「客户是否已存在」永远查不到 → 创建客户时重复插入。
                sql = "SELECT recipient, phone_number, state_follow FROM sales WHERE phone_number = %s"
                
                # 执行查询
                await cursor.execute(sql, (phone_number,))
                
                # 获取查询结果（只返回第一条记录）
                result = await cursor.fetchone()
                
                return result
        
    except Error as e:
        print(f"查询数据库错误: {e}")
        return None

async def get_customer_by_sales(recipient: str, state: int):
    from dbmysql.state_helpers import _ensure_customer_contact_states  # noqa: F401
    try:
        await _ensure_customer_contact_states()
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                # ai_state：1 = AI 已接入，0 = 已暂停（没有 new_client 记录时按接入算，
                # 和 6001 /follower/ai_state 的默认值保持一致）
                if state != 4:
                    sql = """
                        SELECT c.phone_number,
                               MAX(c.pushname) as pushname,
                               MAX(c.pushname_source) as pushname_source,
                               MAX(c.follow_lable) as follow_lable,
                               MAX(c.star_rating) as star_rating,
                               MAX(c.remarks) as remarks,
                               MIN(COALESCE(cs.ai_state, 1)) as ai_state,
                               MAX(COALESCE(cs.followup_state, 0)) as followup_state,
                               MAX(COALESCE(cs.agent_mode, 'turing')) as agent_mode,
                               MAX(COALESCE(CASE WHEN c.state_follow = 4 THEN NULL ELSE cs.state_follow END, c.state_follow)) as state_follow,
                               MAX(COALESCE(cs.is_pinned, 0)) as is_pinned,
                               MAX(lt.last_msg_time) as last_msg_time
                        FROM customers c
                        LEFT JOIN new_client n ON n.phone_number = c.phone_number
                        LEFT JOIN customer_contact_states cs
                          ON cs.phone_number = c.phone_number
                         AND cs.recipient = %s
                        LEFT JOIN (
                            SELECT phone_number, MAX(message_time) AS last_msg_time
                            FROM chat_history_archive
                            WHERE recipient = %s
                            GROUP BY phone_number
                        ) lt ON lt.phone_number = c.phone_number
                        WHERE (c.recipient = %s OR EXISTS (
                            SELECT 1 FROM customer_contacts cc
                            WHERE cc.phone_number = c.phone_number
                              AND cc.recipient = %s
                        )) AND COALESCE(CASE WHEN c.state_follow = 4 THEN NULL ELSE cs.state_follow END, c.state_follow) = %s
                        GROUP BY c.phone_number
                    """
                    await cursor.execute(
                        sql, (recipient, recipient, recipient, recipient, state))
                else:
                    sql = """
                        SELECT c.phone_number,
                               MAX(c.pushname) as pushname,
                               MAX(c.pushname_source) as pushname_source,
                               MAX(c.follow_lable) as follow_lable,
                               MAX(c.star_rating) as star_rating,
                               MAX(c.remarks) as remarks,
                               MIN(COALESCE(n.ai_state, 1)) as ai_state,
                               MAX(COALESCE(n.followup_state, 0)) as followup_state,
                               MAX(COALESCE(n.agent_mode, 'turing')) as agent_mode,
                               MAX(COALESCE(CASE WHEN c.state_follow = 4 THEN NULL ELSE cs.state_follow END, c.state_follow)) as state_follow,
                               MAX(COALESCE(cs.is_pinned, 0)) as is_pinned,
                               MAX(lt.last_msg_time) as last_msg_time
                        FROM customers c
                        LEFT JOIN new_client n ON n.phone_number = c.phone_number
                        LEFT JOIN customer_contact_states cs
                          ON cs.phone_number = c.phone_number
                         AND cs.recipient = %s
                        LEFT JOIN (
                            SELECT phone_number, MAX(message_time) AS last_msg_time
                            FROM chat_history_archive
                            WHERE recipient = %s
                            GROUP BY phone_number
                        ) lt ON lt.phone_number = c.phone_number
                        WHERE COALESCE(CASE WHEN c.state_follow = 4 THEN NULL ELSE cs.state_follow END, c.state_follow) = %s
                        GROUP BY c.phone_number
                    """
                    await cursor.execute(sql, (recipient, recipient, state))

                result = await cursor.fetchall()
                return result
    except Error as e:
        print(f"查询数据库错误: {e}")
        return None

async def get_highseas_by_phone(phone: str):
    
    try:
        # 获取数据库连接
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:

                sql = "SELECT * FROM highseas WHERE phone_number = %s"
                await cursor.execute(sql, (phone,))
                
                # 获取查询结果,返回所有记录
                result = await cursor.fetchall()
                result.reverse()
                return result
        
    except Error as e:
        print(f"查询数据库错误: {e}")
        return None

async def get_expired_customer():
    
    try:
        # 获取数据库连接
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                
                # SQL查询：获取每个客户的最新聊天记录，并计算距离今天的天数
                sql = """
                    SELECT 
                        s1.phone_number,
                        s1.time AS last_contact_time,
                        s1.conversation_id,
                        s1.chat,
                        s1.role,
                        DATEDIFF(NOW(), s1.time) AS days_since_last_contact
                    FROM sales s1
                    INNER JOIN (
                        SELECT 
                            phone_number, 
                            MAX(time) AS max_time
                        FROM sales
                        GROUP BY phone_number
                        HAVING DATEDIFF(NOW(), MAX(time)) > 4
                    ) s2 ON s1.phone_number = s2.phone_number AND s1.time = s2.max_time
                    ORDER BY days_since_last_contact DESC
                """
                
                await cursor.execute(sql)
                results = await cursor.fetchall()
                
                return results
        
    except Error as e:
        print(f"查询数据库错误: {e}")
        return None

async def insert_sales_record(phone_number: str, pushname: str, recipient: str, state: int):
    """
    插入邮件发送记录到 sales 表

    Phase 14：经 6001 `POST /internal/crm/sales_record_insert`。
    失败返回 False，不向上抛。
    """
    try:
        result = await _get_crm_client().insert_sales_record(
            phone_number, pushname, recipient, state)
        if not isinstance(result, dict):
            print(f"[crm-write] sales_record_insert 响应非法: {phone_number}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] sales_record_insert 被拒绝: {phone_number} "
                  f"reason={result.get('reason')}")
            return False
        return True

    except Exception as e:
        print(f"插入sales记录失败: {e}")
        return False

async def insert_highseas(phone_number: str, recipient: str):
    """客户进入公海（Phase 14：经 6001 `POST /internal/crm/highseas_insert`）。"""
    result = await _get_crm_client().insert_highseas(phone_number, recipient)
    if not isinstance(result, dict):
        raise RuntimeError("invalid crm response")
    if not result.get("ok"):
        raise RuntimeError(str(result.get("reason") or "highseas_insert failed"))

async def update_client_email_by_phone(phone: str):
    """
    根据phone字段修改client_infos表中对应记录的email字段值为1

    Phase 13 · Batch 1：经 6001 `POST /internal/crm/client_infos_email`，
    SQL/参数顺序/commit 由 6001 repository 保持与原先逐字一致。

    :return: bool - 修改成功返回True，失败返回False
    """
    try:
        result = await _get_crm_client().update_client_email(phone)
        if not isinstance(result, dict):
            print(f"[crm-write] client_infos_email 响应非法: {phone}")
            return False
        affected_rows = result.get("affected", 0)
        if not result.get("ok"):
            print(f"未找到{phone}的记录，或email字段已是1（影响行数：{affected_rows}）")
            return False
        print(f"成功修改{phone}的记录，email字段已设为1（影响行数：{affected_rows}）")
        return True

    except Exception as e:
        print(f"修改数据库失败: {e}")
        return False

async def update_client_images_by_phone(phone: str):
    """
    根据phone_number字段修改client_infos表中对应记录的images字段值+1

    Phase 13 · Batch 1：经 6001 `POST /internal/crm/client_infos_images_incr`。
    :return: bool - 修改成功返回True，失败返回False
    """
    try:
        result = await _get_crm_client().incr_client_images(phone)
        if not isinstance(result, dict):
            print(f"[crm-write] client_infos_images_incr 响应非法: {phone}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] client_infos_images_incr 被拒绝: {phone} "
                  f"reason={result.get('reason')}")
            return False
        return True

    except Exception as e:
        print(f"[crm-write] client_infos_images_incr 失败: {type(e).__name__}: {e}")
        return False

async def update_email_images_by_phone(image_path: str,phone: str):
    """email_manage.image_url（Phase 13 · Batch 1，经 6001
    `POST /internal/crm/email_manage_image_url`）。"""
    try:
        result = await _get_crm_client().update_email_image(phone, image_path)
        if not isinstance(result, dict):
            print(f"[crm-write] email_manage_image_url 响应非法: {phone}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] email_manage_image_url 被拒绝: {phone} "
                  f"reason={result.get('reason')}")
            return False
        return True

    except Exception as e:
        print(f"[crm-write] email_manage_image_url 失败: {type(e).__name__}: {e}")
        return False

async def update_email_args_by_phone(order_args: str,phone: str):
    """email_manage.order_args（Phase 13 · Batch 1，经 6001
    `POST /internal/crm/email_manage_order_args`）。"""
    try:
        result = await _get_crm_client().update_email_args(phone, order_args)
        if not isinstance(result, dict):
            print(f"[crm-write] email_manage_order_args 响应非法: {phone}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] email_manage_order_args 被拒绝: {phone} "
                  f"reason={result.get('reason')}")
            return False
        return True

    except Exception as e:
        print(f"[crm-write] email_manage_order_args 失败: {type(e).__name__}: {e}")
        return False

async def update_client_send_video(phone: str, value: int):
    """client_infos.sent_video（Phase 13 · Batch 1，经 6001
    `POST /internal/crm/client_infos_sent_video`）。"""
    try:
        result = await _get_crm_client().set_client_sent_video(phone, value)
        if not isinstance(result, dict):
            print(f"[crm-write] client_infos_sent_video 响应非法: {phone}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] client_infos_sent_video 被拒绝: {phone} "
                  f"reason={result.get('reason')}")
            return False
        return True

    except Exception as e:
        print(f"[crm-write] client_infos_sent_video 失败: {type(e).__name__}: {e}")
        return False

async def update_visitor_video(phone: str, value: int):
    """client_infos.visitor_video（Phase 13 · Batch 1，经 6001
    `POST /internal/crm/client_infos_visitor_video`）。"""
    try:
        result = await _get_crm_client().set_visitor_video(phone, value)
        if not isinstance(result, dict):
            print(f"[crm-write] client_infos_visitor_video 响应非法: {phone}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] client_infos_visitor_video 被拒绝: {phone} "
                  f"reason={result.get('reason')}")
            return False
        return True

    except Exception as e:
        print(f"[crm-write] client_infos_visitor_video 失败: {type(e).__name__}: {e}")
        return False


async def get_primary_recipient(phone: str) -> str:
    from dbmysql.state_helpers import _resolve_recipient  # noqa: F401
    """客户的主归属业务员（customers.recipient）。共享客户仍保留原主归属。"""
    return await _resolve_recipient(phone)

async def ensure_recipient_state(phone: str, recipient: str) -> bool:
    from dbmysql.state_helpers import _ensure_customer_contact_states  # noqa: F401
    """
    客户同时联系了第二个业务员时，为该业务员补一条独立状态。

    Phase 14：经 6001 `POST /internal/crm/ensure_recipient_state`。
    6001 侧保持原 SQL：contacts + states 用 INSERT IGNORE，最后汇总回写
    new_client（同一连接、一次 commit）。本地仍保留建表/补列守卫。
    失败返回 False，不向上抛。
    """
    if not phone or not recipient:
        return False
    try:
        await _ensure_customer_contact_states()
        result = await _get_crm_client().ensure_recipient_state(phone, recipient)
        if not isinstance(result, dict):
            print(f"[crm-write] ensure_recipient_state 响应非法: {phone}/{recipient}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] ensure_recipient_state 被拒绝: {phone}/{recipient} "
                  f"reason={result.get('reason')}")
            return False
        return True
    except Exception as e:
        print(f"补共享客户状态失败 {phone}/{recipient}: {e}")
        return False

async def get_customer_state(phone: str, recipient: Optional[str] = None):
    """
    读取客户当前跟进状态。
    传 recipient 时读该业务员自己的状态；没传时兼容旧逻辑读 customers。
    查不到返回 None
    """
    try:
        p = phone if phone.endswith('@c.us') else phone + '@c.us'
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                if recipient:
                    await cursor.execute(
                        "SELECT COALESCE(cs.state_follow, c.state_follow) AS state_follow "
                        "FROM customers c "
                        "LEFT JOIN customer_contact_states cs "
                        "  ON cs.phone_number=c.phone_number AND cs.recipient=%s "
                        "WHERE c.phone_number=%s LIMIT 1", (recipient, p))
                else:
                    await cursor.execute(
                        "SELECT state_follow FROM customers WHERE phone_number = %s LIMIT 1", (p,)
                    )
                row = await cursor.fetchone()
                return row['state_follow'] if row else None
    except Exception as e:
        print(f"读取客户状态失败: {e}")
        return None

async def get_customer_thanks_info(phone: str):
    """
    读取客户的感谢信相关信息：{recipient, thanks_sent_at}
    查不到返回 None
    """
    try:
        p = phone if phone.endswith('@c.us') else phone + '@c.us'
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT recipient, thanks_sent_at FROM customers WHERE phone_number = %s LIMIT 1",
                    (p,)
                )
                return await cursor.fetchone()
    except Exception as e:
        print(f"读取感谢信信息失败: {e}")
        return None

async def mark_thanks_sent(phone: str):
    """记录成交感谢信已发送（去重用）

    Phase 13 · Batch 2：经 6001 `POST /internal/crm/customer_thanks_sent_batch2`，
    6001 侧保持「号码补 @c.us + NOW()」的原 SQL 语义。
    """
    try:
        p = phone if phone.endswith('@c.us') else phone + '@c.us'
        result = await _get_crm_client().mark_customer_thanks_sent(phone)
        if not isinstance(result, dict):
            print(f"[crm-write] customer_thanks_sent_batch2 响应非法: {p}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] customer_thanks_sent_batch2 被拒绝: {p} "
                  f"reason={result.get('reason')}")
            return False
        print(f"感谢信已标记为发送: {p}")
        return True
    except Exception as e:
        print(f"标记感谢信失败: {e}")
        return False

async def update_customer_info(
    phone: str,
    email: Optional[str] = None,
    company: Optional[str] = None,
    pushname: Optional[str] = None,
    project_info: Optional[str] = None,
    country: Optional[str] = None,
):
    """
    统一更新客户信息 — 前端表单一次性提交所有字段

    - email, company, pushname, country → 更新 customers 表
    - project_info → 更新 sales 表

    Phase 13 · Batch 2：经 6001 `POST /internal/crm/customer_fields_batch2`，
    两张表同一连接、一次 commit，SQL 与原先逐字一致。

    只更新传入的非 None 字段
    """
    try:
        result = await _get_crm_client().update_customer_info_batch2(
            phone, email, company, pushname, project_info, country)
        if not isinstance(result, dict):
            print(f"[crm-write] customer_fields_batch2 响应非法: {phone}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] customer_fields_batch2 被拒绝: {phone} "
                  f"reason={result.get('reason')}")
            return False
        print(f'[crm-write] 统一更新客户信息成功: phone={phone}')
        return True

    except Exception as e:
        print(f"统一更新客户信息失败: {e}")
        return False

async def get_post_deal_stage(phone: str) -> int:
    try:
        from dbmysql.connection import get_db_connection
        p = phone if phone.endswith('@c.us') else phone + '@c.us'
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT post_deal_stage, state_follow FROM customers WHERE phone_number = %s",
                    (p,),
                )
                row = await cursor.fetchone()
                if not row:
                    return -1
                if int(row.get("state_follow") or 0) != 3:
                    return -1
                return int(row.get("post_deal_stage") or 0)
    except Exception as e:
        print(f"[成交后] 读阶段失败: {e}")
        return -1

async def set_post_deal_stage(phone: str, stage: int) -> bool:
    """成交后阶段（Phase 13 · Batch 2：复用 6001 `POST /internal/crm/post_deal_stage`）。

    与 6003 原实现等价：号码补 @c.us 后写 customers.post_deal_stage。
    失败返回 False，不向上抛。
    """
    try:
        p = phone if phone.endswith('@c.us') else phone + '@c.us'
        result = await _get_crm_client().set_post_deal_stage(phone, stage)
        if not isinstance(result, dict):
            print(f"[crm-write] post_deal_stage 响应非法: {p}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] post_deal_stage 被拒绝: {p} "
                  f"reason={result.get('reason')}")
            return False
        print(f"[成交后] {p} 阶段 -> {stage}")
        return True
    except Exception as e:
        print(f"[成交后] 写阶段失败: {e}")
        return False

async def get_pinned(phone: str, recipient: Optional[str] = None) -> int:
    from dbmysql.state_helpers import _ensure_customer_contact_states  # noqa: F401
    """是否置顶：1 置顶，0 否；查不到按 0。

    置顶是「每个业务员各自一套」：存 customer_contact_states.is_pinned。
    不传 recipient 时才退回旧的 new_client 全局置顶。
    """
    try:
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                if recipient:
                    await _ensure_customer_contact_states()
                    await cursor.execute(
                        "SELECT is_pinned FROM customer_contact_states "
                        "WHERE phone_number=%s AND recipient=%s",
                        (phone, recipient))
                    row = await cursor.fetchone()
                    return 1 if row and int(row.get("is_pinned") or 0) else 0
                await cursor.execute(
                    "SELECT is_pinned FROM new_client WHERE phone_number = %s", (phone,))
                row = await cursor.fetchone()
                return 1 if row and int(row.get("is_pinned") or 0) else 0
    except Exception as e:
        print(f"查询置顶失败: {e}")
        return 0

async def set_pinned(phone: str, pinned: int = 1, recipient: Optional[str] = None) -> bool:
    """设置置顶（Phase 13：经 6001 `POST /internal/crm/pinned`）。

    传了 recipient → 只改这个业务员自己的置顶（customer_contact_states.is_pinned）；
    不传 → 退回旧行为，写 new_client.is_pinned（全局）。
    两种分支 6001 端点都支持，返回是否成功；失败返回 False，不向上抛。
    """
    try:
        v = 1 if int(pinned) else 0
        result = await _get_crm_client().set_pinned(phone, recipient or "", v)
        if not isinstance(result, dict):
            print(f"[crm-write] pinned 响应非法: {phone}/{recipient or ''}")
            return False
        if not result.get("ok"):
            print(f"[crm-write] pinned 被拒绝: {phone}/{recipient or ''} "
                  f"reason={result.get('reason')}")
            return False
        if recipient:
            print(f"置顶已设置（按业务员）: {phone}/{recipient} -> {v}")
        else:
            print(f"置顶已设置: {phone} -> {v}")
        return True
    except Exception as e:
        print(f"设置置顶失败（CRM 调用）: {type(e).__name__}: {e}")
        return False


async def business_states(phones: list[str]) -> dict:
    """批量读取 customers.state_follow（只读）。"""
    if not phones:
        return {}
    placeholders = ",".join(["%s"] * len(phones))
    try:
        async with db() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    f"SELECT phone_number, state_follow FROM customers "
                    f"WHERE BINARY phone_number IN ({placeholders})",
                    tuple(phones))
                rows = await cursor.fetchall() or []
        return {r["phone_number"]: int(r["state_follow"] or 0) for r in rows}
    except Exception as e:
        print(f"批量查询客户状态失败: {e}")
        return {}
