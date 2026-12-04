"""CRM 内部写接口的数据访问层（Phase 7 · Batch 1）。

与 6003 原 `caozuo` 写入语义保持一致（同一数据库、同一校验规则）。
只做 SQL 与事务，不含 HTTP 逻辑。

Phase 13 · Batch 1 追加：6003 单表低风险字段直写（client_infos / email_manage /
new_client.business_card）的 SQL 逐字迁入，单连接单 commit。
"""
import json
import re
from datetime import datetime
from typing import Optional

import aiomysql

from common_func.db_infra import get_db_connection


# ---------------- 归属校验 ----------------

async def has_contact(phone: str, recipient: str) -> bool:
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT 1 FROM customers c WHERE BINARY c.phone_number=BINARY %s "
                "AND (BINARY c.recipient=BINARY %s OR EXISTS ("
                "SELECT 1 FROM customer_contacts cc "
                "WHERE BINARY cc.phone_number=BINARY c.phone_number "
                "AND BINARY cc.recipient=BINARY %s)) LIMIT 1",
                (phone, recipient, recipient))
            return bool(await cur.fetchone())


async def resolve_recipient(phone: str) -> str:
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT DISTINCT recipient FROM customers "
                "WHERE BINARY phone_number=BINARY %s AND recipient IS NOT NULL "
                "AND recipient <> '' LIMIT 2", (phone,))
            rows = await cur.fetchall() or []
    owners = [str(r.get("recipient") or "") for r in rows if r.get("recipient")]
    return owners[0] if len(owners) == 1 else ""


async def sync_legacy_state(phone: str) -> None:
    """把 customer_contact_states 汇总回写 new_client。"""
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            from repositories.crm_state_write_repository import sync_legacy_full
            await sync_legacy_full(cur, phone)
        await conn.commit()


# ---------------- 状态写入 ----------------

async def set_ai_state(phone: str, recipient: str, enabled: int) -> bool:
    value = 1 if int(enabled) else 0
    if not recipient:
        recipient = await resolve_recipient(phone)
    if not recipient:
        return False
    if not await has_contact(phone, recipient):
        print(f"[crm-write] set_ai_state 未关联联系人 {phone}/{recipient}")
        return False
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            from repositories.crm_state_write_repository import set_ai_state_simple
            await set_ai_state_simple(cur, phone, recipient, value)
        await conn.commit()
    await sync_legacy_state(phone)
    return True


async def set_agent_mode(phone: str, recipient: str, mode: str) -> bool:
    if mode not in ("turing", "followup", "post_deal", "activation"):
        return False
    followup = 1 if mode in ("followup", "activation") else 0
    if not recipient:
        recipient = await resolve_recipient(phone)
    if not recipient or not await has_contact(phone, recipient):
        return False
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            from repositories.crm_state_write_repository import set_agent_mode as _set
            await _set(cur, phone, recipient, mode, followup)
        await conn.commit()
    await sync_legacy_state(phone)
    return True


async def set_agent_mode_global(phone: str, mode: str) -> bool:
    """全局更新 agent_mode（无唯一 recipient 时的兼容语义）。

    与 6003 原兜底 SQL 完全一致：更新 new_client 及该号码全部
    customer_contact_states。只由 6001 执行。
    """
    if mode not in ("turing", "followup", "post_deal", "activation"):
        return False
    followup = 1 if mode in ("followup", "activation") else 0
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            from repositories.crm_state_write_repository import set_agent_mode_global as _set
            await _set(cur, phone, mode, followup)
        await conn.commit()
    return True


async def set_followup_state_global(phone: str, enabled: int) -> bool:
    """全局更新 followup_state（无唯一 recipient 的兼容语义）。"""
    value = 1 if int(enabled) else 0
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            from repositories.crm_state_write_repository import set_followup_global
            await set_followup_global(cur, phone, value)
        await conn.commit()
    return True


async def set_followup_state(phone: str, recipient: str, enabled: int) -> bool:
    value = 1 if int(enabled) else 0
    if not recipient:
        recipient = await resolve_recipient(phone)
    if value:
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT profile_confirmed FROM new_client "
                    "WHERE BINARY phone_number=BINARY %s", (phone,))
                row = await cur.fetchone() or {}
        if not int(row.get("profile_confirmed") or 0):
            return False
    if not recipient or not await has_contact(phone, recipient):
        return False
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            from repositories.crm_state_write_repository import set_followup_state as _set
            await _set(cur, phone, recipient, value)
        await conn.commit()
    await sync_legacy_state(phone)
    return True


async def set_profile_confirmed(phone: str, confirmed: int) -> bool:
    value = 1 if int(confirmed) else 0
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            from repositories.crm_state_write_repository import set_profile_confirmed as _set
            await _set(cur, phone, value)
        await conn.commit()
    return True


async def set_pinned(phone: str, recipient: str, pinned: int) -> bool:
    value = 1 if int(pinned) else 0
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            if recipient:
                from repositories.crm_state_write_repository import set_pinned_state
                await set_pinned_state(cur, phone, recipient, value)
            else:
                from repositories.crm_state_write_repository import set_pinned_global
                await set_pinned_global(cur, phone, value)
        await conn.commit()
    return True


# ---------------- 客户资料 ----------------

async def set_takeover(phone: str, recipient: str, by: str = "",
                       reason: str = "manual") -> bool:
    """Phase 28：customer_contact_states 接管的唯一写入口。"""
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            from repositories.crm_state_write_repository import set_takeover_combined
            await set_takeover_combined(cur, phone, recipient, by, reason)
        await conn.commit()
    return True


async def clear_takeover(phone: str, recipient: str) -> bool:
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            from repositories.crm_state_write_repository import clear_takeover as _clear
            await _clear(cur, phone, recipient)
            changed = cur.rowcount or 0
        await conn.commit()
    return changed > 0


async def update_client_info(phone: str, user_info=None, project_info=None,
                             country=None, tool_mode: bool = True) -> tuple:
    fields, params = [], []
    if user_info is not None:
        fields.append("user_info=%s")
        params.append(user_info)
    if project_info is not None:
        fields.append("project_info=%s")
        params.append(project_info)
    if country is not None:
        fields.append("country=%s")
        params.append(country)
    if not fields:
        return True, "no_change"
    table = "client_infos" if tool_mode else "sales"
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            if tool_mode:
                await cur.execute(
                    f"UPDATE {table} SET {', '.join(fields)} WHERE phone_number=%s",
                    tuple(params + [phone]))
            else:
                from repositories.crm_sales_write_repository import update_fields_by_phone
                await update_fields_by_phone(cur, phone, dict(zip(
                    [f.split("=%s")[0] for f in fields], params)))
                if country is not None:
                    from repositories.crm_customer_write_repository import set_country
                    await set_country(cur, phone, country)
            changed = cur.rowcount or 0
        await conn.commit()
    return (True, "success") if changed else (False, "not_found")


async def set_business_card(phone: str) -> bool:
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            from repositories.crm_state_write_repository import set_business_card as _set
            await _set(cur, phone)
        await conn.commit()
    return True


async def set_images(phone: str, value: int = 0) -> bool:
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE client_infos SET images=%s WHERE phone_number=%s",
                (int(value), phone))
        await conn.commit()
    return True


async def update_state(phone: str, state: int, recipient: Optional[str] = None) -> bool:
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            if recipient:
                from repositories.crm_state_write_repository import set_state_follow
                await set_state_follow(cur, phone, recipient, int(state))
            from repositories.crm_customer_write_repository import set_state_follow as _set_customer_state
            await _set_customer_state(cur, phone, int(state))
        await conn.commit()
    return True


# ---------------- 成交 / 感谢 / 交接 ----------------

async def set_post_deal_stage(phone: str, stage: int) -> bool:
    p = phone if phone.endswith("@c.us") else phone + "@c.us"
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            from repositories.crm_customer_write_repository import set_post_deal_stage as _set_stage
            await _set_stage(cur, p, int(stage))
        await conn.commit()
    return True


async def mark_thanks_sent(phone: str) -> bool:
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            from repositories.crm_customer_write_repository import mark_thanks_sent as _mark
            await _mark(cur, phone)
        await conn.commit()
    return True


async def link_contact(phone: str, recipient: str) -> bool:
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "INSERT IGNORE INTO customer_contacts (phone_number, recipient) "
                "VALUES (%s,%s)", (phone, recipient))
            await cur.execute(
                "INSERT IGNORE INTO customer_contact_states "
                "(phone_number, recipient) VALUES (%s,%s)", (phone, recipient))
        await conn.commit()
    return True


async def update_customer_info(phone: str, email=None, company=None,
                               pushname=None, project_info=None,
                               country=None) -> bool:
    fields, params = [], []
    for name, value in (("email", email), ("company", company),
                        ("pushname", pushname), ("project_info", project_info),
                        ("country", country)):
        if value is not None:
            fields.append(f"{name}=%s")
            params.append(value)
    if not fields:
        return True
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            from repositories.crm_customer_write_repository import update_by_phone
            await update_by_phone(cur, phone, dict(zip(
                [f.split("=%s")[0] for f in fields], params)))
        await conn.commit()
    return True


# ---------------- 单表写（Phase 13 · Batch 1） ----------------
# 与 6003 原 repository 函数逐字同 SQL、同参数顺序、同 commit 行为：
# 一个连接、一次 commit；`affected_rows == 0` 表示未命中记录 / 值未变化。


async def update_client_email_by_phone(phone: str) -> bool:
    """client_infos.email 置 0（原 6003 `update_client_email_by_phone`）。"""
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            sql = """
                    UPDATE client_infos
                    SET email = %s
                    WHERE phone_number = %s
                """
            await cur.execute(sql, (0, phone))
            affected_rows = cur.rowcount or 0
        await conn.commit()
    return affected_rows > 0


async def update_client_images_by_phone(phone: str) -> bool:
    """client_infos.images 自增 1（原 6003 `update_client_images_by_phone`）。"""
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            sql = """
                    UPDATE client_infos
                    SET images = images + 1
                    WHERE phone_number = %s
                """
            await cur.execute(sql, (phone,))
            affected_rows = cur.rowcount or 0
        await conn.commit()
    return affected_rows > 0


async def update_client_sent_video(phone: str, value: int) -> bool:
    """client_infos.sent_video（原 6003 `update_client_send_video`）。"""
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            sql = """
                    UPDATE client_infos
                    SET sent_video = %s
                    WHERE phone_number = %s
                """
            await cur.execute(sql, (value, phone))
            affected_rows = cur.rowcount or 0
        await conn.commit()
    return affected_rows > 0


async def update_visitor_video(phone: str, value: int) -> bool:
    """client_infos.visitor_video（原 6003 `update_visitor_video`）。"""
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            sql = """
                    UPDATE client_infos
                    SET visitor_video = %s
                    WHERE phone_number = %s
                """
            await cur.execute(sql, (value, phone))
            affected_rows = cur.rowcount or 0
        await conn.commit()
    return affected_rows > 0


async def write_client_project_info(phone: str, payload: str) -> bool:
    """client_infos.project_info + time（原 6003 `project_backfill._write`）。

    先 UPDATE；没有命中行时 INSERT。两条语句同一连接、同一次 commit。
    """
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE client_infos SET project_info=%s, time=NOW() WHERE phone_number=%s",
                (payload, phone))
            if cur.rowcount == 0:
                await cur.execute(
                    "INSERT INTO client_infos (phone_number, project_info, time) "
                    "VALUES (%s,%s,NOW())", (phone, payload))
        await conn.commit()
    return True


async def update_email_images_by_phone(image_path: str, phone: str) -> bool:
    """email_manage.image_url（原 6003 `update_email_images_by_phone`）。"""
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            sql = """
                    UPDATE email_manage
                    SET image_url = %s
                    WHERE phone_number = %s
                """
            await cur.execute(sql, (image_path, phone))
            affected_rows = cur.rowcount or 0
        await conn.commit()
    return affected_rows > 0


async def update_email_args_by_phone(order_args: str, phone: str) -> bool:
    """email_manage.order_args（原 6003 `update_email_args_by_phone`）。"""
    async with get_db_connection() as conn:
        async with conn.cursor() as cur:
            sql = """
                    UPDATE email_manage
                    SET order_args = %s
                    WHERE phone_number = %s
                """
            await cur.execute(sql, (order_args, phone))
            affected_rows = cur.rowcount or 0
        await conn.commit()
    return affected_rows > 0


async def insert_email_record(phone_number: str, recipient=None) -> bool:
    """email_manage 插入一条发送记录（原 6003 `insert_email_record`）。

    唯一键冲突（1062）视为成功，与 6003 原语义一致；其它异常向上抛。
    """
    try:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                insert_sql = """
                    INSERT INTO email_manage (phone_number, recipient, send_time)
                    VALUES (%s, %s, %s)
                """
                send_time = datetime.now()
                await cur.execute(insert_sql, (phone_number, recipient, send_time))
                await conn.commit()
            return True
    except aiomysql.IntegrityError as e:
        if e.args and e.args[0] == 1062:
            print(f"手机号 {phone_number} 已存在，视为成功")
            return True
        raise


async def update_client_business_card(phone: str) -> bool:
    """new_client.business_card = customers.recipient（原 6003 同名函数）。

    customers 查不到负责人时写 'AiMark'；只写 new_client 一张表，
    读取与写入同一连接、一次 commit。
    """
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            query_customer_sql = """
                    SELECT recipient
                    FROM customers
                    WHERE phone_number = %s
                """
            await cur.execute(query_customer_sql, (phone,))
            customer_result = await cur.fetchone()

            if not customer_result or not customer_result.get("recipient"):
                recipient = "AiMark"
            else:
                recipient = customer_result["recipient"]

            from repositories.crm_state_write_repository import upsert_business_card
            affected_rows = await upsert_business_card(cur, phone, recipient)
        await conn.commit()
    return affected_rows > 0


# ---------------- Phase 13 · Batch 2：customers / sales 展示字段 ----------------
# 原 6003 函数的 SQL 逐字迁入：参数顺序、UPDATE 语义、commit 次数保持一致。
# 多表函数（update_client_info_batch2 / upsert_email_summary_batch2）
# 同一连接、一次 commit，保持原原子性。

def _extract_name_from_user_info(user_info) -> str:
    """从 AI 写的 user_info 里取出客户姓名（与 6003 `caozuo` 逐字一致）。"""
    if not user_info:
        return ""
    text = str(user_info).strip()
    if not text:
        return ""

    # ① JSON
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            for k in ("Name", "name", "姓名", "pushname"):
                v = data.get(k)
                if v and str(v).strip():
                    return str(v).strip()
            return ""
    except Exception:
        pass

    # ② key: value 文本（每行一条）
    for line in text.splitlines():
        m = re.match(r"\s*(?:Name|name|姓名|pushname)\s*[:：]\s*(.+)", line)
        if m:
            return m.group(1).strip().strip("\"'")
    # ③ 模型只传了一个纯名字：没有邮箱、链接、冒号，1~5 个词
    plain = text.strip().strip("\"'")
    if plain and "@" not in plain and "http" not in plain.lower() and ":" not in plain:
        words = plain.split()
        if 1 <= len(words) <= 5 and len(plain) <= 80:
            return plain
    return ""


async def update_stars_by_phone_batch2(
        phone: str,
        follow_lable: Optional[str] = None,
        star_rating: Optional[str] = None,
        remarks: Optional[str] = None,
        recipient: Optional[str] = None) -> bool:
    """sales.follow_lable/star_rating/remarks（原 6003 同名函数）。"""
    update_fields, params = [], []
    if follow_lable is not None:
        update_fields.append("follow_lable = %s")
        params.append(follow_lable)
    if star_rating is not None:
        update_fields.append("star_rating = %s")
        params.append(star_rating)
    if remarks is not None:
        update_fields.append("remarks = %s")
        params.append(remarks)
    if not update_fields:
        return True

    async with get_db_connection() as conn:
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                from repositories.crm_sales_write_repository import update_fields_by_phone
                sales_affected = await update_fields_by_phone(cur, phone, dict(zip(
                    [f.split(" = ")[0] for f in update_fields], params)))

                if recipient:
                    await cur.execute(
                        "SELECT recipient FROM customers WHERE phone_number = %s",
                        (phone,))
                    customer = await cur.fetchone()
                    if customer:
                        existing_recipient = customer.get("recipient")
                        if existing_recipient == recipient:
                            customer_fields, customer_params = [], []
                            if follow_lable is not None:
                                customer_fields.append("follow_lable = %s")
                                customer_params.append(follow_lable)
                            if star_rating is not None:
                                customer_fields.append("star_rating = %s")
                                customer_params.append(star_rating)
                            if remarks is not None:
                                customer_fields.append("remarks = %s")
                                customer_params.append(remarks)
                            if customer_fields:
                                from repositories.crm_customer_write_repository import (
                                    update_by_phone_and_recipient)
                                fields = {}
                                if follow_lable is not None:
                                    fields["follow_lable"] = follow_lable
                                if star_rating is not None:
                                    fields["star_rating"] = star_rating
                                if remarks is not None:
                                    fields["remarks"] = remarks
                                await update_by_phone_and_recipient(
                                    cur, phone, recipient, fields)
                                print(f"[同步] 更新customers表: phone={phone}, "
                                      f"recipient={recipient}")
                        else:
                            print(f"[跳过同步] 客户{phone}负责人不匹配, "
                                  f"当前负责人={existing_recipient}, 操作员={recipient}")
                    else:
                        print(f"[跳过同步] 客户不存在于customers表: {phone}")
                else:
                    print("[跳过同步] 未传入recipient，跳过同步customers表")

            await conn.commit()
            return sales_affected > 0
        except Exception:
            await conn.rollback()
            raise


async def update_pushname_by_phone_batch2(phone: str, pushname: str) -> bool:
    """customers.pushname（+ manual 来源）并同步 sales（原 6003 同名函数）。"""
    async with get_db_connection() as conn:
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                from repositories.crm_customer_write_repository import set_pushname_manual
                await set_pushname_manual(cur, phone, pushname)
                affected_rows = cur.rowcount or 0
                from repositories.crm_sales_write_repository import update_pushname_by_phone
                await update_pushname_by_phone(cur, phone, pushname, spaced=True)
            await conn.commit()
            return affected_rows > 0
        except Exception:
            await conn.rollback()
            raise


async def update_customer_info_batch2(phone: str, email=None, company=None,
                                      pushname=None, project_info=None,
                                      country=None) -> bool:
    """customers 展示字段 + sales.project_info（原 6003 `update_customer_info`）。

    与 6001 `/customer_fields`（`update_customer_info`）不同：
      · pushname 同时置 pushname_source='manual'、remarks=NULL；
      · project_info 写 sales，而不是 customers；
      · 多表同一连接、一次 commit。
    """
    async with get_db_connection() as conn:
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                from repositories.crm_customer_write_repository import update_info_manual
                await update_info_manual(
                    cur, phone, email=email, company=company,
                    pushname=pushname, country=country)

                if project_info is not None:
                    from repositories.crm_sales_write_repository import update_project_info_by_phone
                    await update_project_info_by_phone(cur, phone, project_info)
            await conn.commit()
            return True
        except Exception:
            await conn.rollback()
            raise


async def mark_thanks_sent_batch2(phone: str) -> bool:
    """customers.thanks_sent_at = NOW()（原 6003 `mark_thanks_sent`）。

    原函数会先把号码补成 `@c.us` 再写；现有 `/thanks_sent` 不做补全，
    语义不同，故单独保留 batch2 端点。
    """
    p = phone if phone.endswith("@c.us") else phone + "@c.us"
    async with get_db_connection() as conn:
        try:
            async with conn.cursor() as cur:
                from repositories.crm_customer_write_repository import mark_thanks_sent as _mark
                await _mark(cur, p)
            await conn.commit()
            return True
        except Exception:
            await conn.rollback()
            raise


async def update_client_info_batch2(phone: str, user_info=None,
                                    project_info=None, country=None,
                                    tool_mode: bool = False) -> tuple:
    """客户资料多表写（原 6003 `update_client_info`）。

    · user_info / project_info 写 client_infos（tool_mode）或 sales；
    · tool_mode=False 且传 country 时补 customers.country；
    · user_info 里带姓名时覆盖 customers.pushname + sales.pushname；
    · 同一连接、一次 commit。
    返回 (ok, reason)；reason="no_change" 对应原 `No fields to update`。
    """
    update_fields, params = [], []
    if user_info is not None:
        update_fields.append("user_info = %s")
        params.append(user_info)
    if project_info is not None:
        update_fields.append("project_info = %s")
        params.append(project_info)

    if not update_fields and country is None:
        return True, "no_change"

    async with get_db_connection() as conn:
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                if update_fields:
                    if tool_mode:
                        sql = ("UPDATE client_infos SET "
                               + ", ".join(update_fields)
                               + " WHERE phone_number = %s")
                        await cur.execute(sql, params + [phone])
                    else:
                        from repositories.crm_sales_write_repository import update_fields_by_phone
                        await update_fields_by_phone(cur, phone, dict(zip(
                            [f.split(" = ")[0].split("=%s")[0] for f in update_fields],
                            params)))

                if not tool_mode and country is not None:
                    from repositories.crm_customer_write_repository import set_country
                    await set_country(cur, phone, country)

                # 客户自己在聊天里报了名字 → 覆盖掉 WhatsApp 那个未确认的昵称
                if user_info is not None:
                    try:
                        _new_name = _extract_name_from_user_info(user_info)
                        if _new_name:
                            await cur.execute(
                                "SELECT pushname, pushname_source FROM customers "
                                "WHERE phone_number = %s LIMIT 1", (phone,))
                            _row = await cur.fetchone() or {}
                            _cur_name = str(_row.get("pushname") or "").strip()
                            _src = str(_row.get("pushname_source") or "").strip()
                            # 只在「还没确认过 / 来自 WhatsApp」时覆盖，
                            # 业务员手动改过的名字不动
                            if _src in ("", "whatsapp") and \
                                    _new_name.strip().lower() != _cur_name.lower():
                                from repositories.crm_customer_write_repository import set_pushname_chat
                                await set_pushname_chat(cur, phone, _new_name)
                                from repositories.crm_sales_write_repository import update_pushname_by_phone
                                await update_pushname_by_phone(cur, phone, _new_name, spaced=True)
                                print(f"[姓名] 客户自报姓名，覆盖 WhatsApp 昵称: "
                                      f"{phone} {_cur_name!r} → {_new_name!r}")
                    except Exception as _ne:
                        print(f"[姓名] 覆盖昵称失败（忽略）: {_ne}")

            await conn.commit()
            return True, "success"
        except Exception:
            await conn.rollback()
            raise


async def ensure_deal_customer_batch2(phone: str, recipient: str,
                                      product: str) -> bool:
    """成交客户落库（原 6003 `agent_repository.ensure_deal_customer`）。

    存在则更新为成交状态并清空感谢信标记，不存在则插入；同一连接一次 commit。
    """
    async with get_db_connection() as conn:
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT id FROM customers WHERE phone_number = %s", (phone,))
                row = await cur.fetchone()
                if row:
                    from repositories.crm_customer_write_repository import ensure_deal_customer
                    await ensure_deal_customer(cur, phone, recipient, product)
                else:
                    from repositories.crm_customer_write_repository import insert_deal_customer
                    await insert_deal_customer(cur, phone, recipient, product)
            await conn.commit()
            return True
        except Exception:
            await conn.rollback()
            raise


async def ensure_ifp_customer_batch2(phone: str, recipient: str,
                                     pushname: str = "") -> dict:
    """IFP「查 + 建」客户（原 6003 `ifp_agent.ensure_customer`）。

    已有号码直接返回 exists（一个字都不改），没有则新建；一次 commit。
    """
    async with get_db_connection() as conn:
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT id, recipient FROM customers WHERE phone_number = %s",
                    (phone,))
                row = await cur.fetchone()
                if row:
                    return {"state": "exists", "phone": phone,
                            "recipient": row.get("recipient")}

                from repositories.crm_customer_write_repository import insert_ifp_customer
                await insert_ifp_customer(cur, phone, recipient, pushname)
                print(f"[IFP] 新客户已进入 CRM: {phone} -> {recipient}")
            await conn.commit()
            return {"state": "created", "phone": phone, "recipient": recipient}
        except Exception:
            await conn.rollback()
            raise


def _clean(v) -> str:
    return str(v or "").strip()


async def upsert_email_summary_batch2(phone: str, data: dict,
                                      from_email: str = "",
                                      today: str = "") -> str:
    """邮件总结写入 client_infos + customers（原 6003 `summarize_email_to_customer`）。

    读取已有 client_infos（ORDER BY id DESC LIMIT 1）、合并 user_info/project_info
    后写回；customers 空字段用 COALESCE 补齐。同一连接、一次 commit。
    返回合并后的 details（与 6003 返回值一致）。
    """
    details = _clean((data or {}).get("details"))
    if not details:
        raise ValueError("empty details")

    user_bits = []
    for key, label in (("name", "Name"), ("company", "Company"),
                       ("email", "Email"), ("country", "Country")):
        v = _clean((data or {}).get(key))
        if v:
            user_bits.append(f"{label}: {v}")
    new_user_info = "\n".join(user_bits)

    async with get_db_connection() as conn:
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT id, user_info, project_info FROM client_infos "
                    "WHERE phone_number=%s ORDER BY id DESC LIMIT 1", (phone,))
                row = await cur.fetchone()

                old_user = (row or {}).get("user_info") or ""
                old_proj = (row or {}).get("project_info") or ""
                if isinstance(old_proj, (bytes, bytearray)):
                    old_proj = old_proj.decode("utf-8", "ignore")
                try:
                    proj = json.loads(old_proj) if old_proj else {}
                    if not isinstance(proj, dict):
                        proj = {}
                except Exception:
                    proj = {}

                old_details = _clean(proj.get("details"))
                if details in old_details:
                    merged_details = old_details
                elif old_details:
                    merged_details = f"{old_details}｜邮件补充：{details}"
                else:
                    merged_details = details
                proj["details"] = merged_details[:2000]
                proj["follow_time"] = today

                # user_info：整段包含就不动，否则合并（保留原内容在前）
                if new_user_info and new_user_info.lower() not in old_user.lower():
                    merged_user = ((old_user + "\n" + new_user_info).strip()
                                   if old_user else new_user_info)
                else:
                    merged_user = old_user

                if row:
                    await cur.execute(
                        "UPDATE client_infos SET user_info=%s, project_info=%s, "
                        "time=NOW() WHERE id=%s",
                        (merged_user,
                         json.dumps(proj, ensure_ascii=False), row["id"]))
                else:
                    await cur.execute(
                        "INSERT INTO client_infos "
                        "(phone_number, user_info, project_info, time) "
                        "VALUES (%s,%s,%s,NOW())",
                        (phone, merged_user,
                         json.dumps(proj, ensure_ascii=False)))

                # customers 里空着的字段补上（不覆盖已填）
                # ⚠️ 各列有长度上限：country 20 / company 100 / product 15
                sets, vals = [], []
                for col, key, limit in (("company", "company", 100),
                                        ("country", "country", 20),
                                        ("product", "product", 15)):
                    v = _clean((data or {}).get(key))
                    if v:
                        sets.append(f"{col}=COALESCE(NULLIF({col},''), %s)")
                        vals.append(v[:limit])
                if from_email:
                    sets.append("email=COALESCE(NULLIF(email,''), %s)")
                    vals.append(from_email.lower())
                if sets:
                    from repositories.crm_customer_write_repository import coalesce_fields
                    values = {}
                    for col, key, limit in (("company", "company", 100),
                                            ("country", "country", 20),
                                            ("product", "product", 15)):
                        v = _clean((data or {}).get(key))
                        if v:
                            values[col] = v[:limit]
                    if from_email:
                        values["email"] = from_email.lower()
                    await coalesce_fields(cur, phone, values)
            await conn.commit()
            return merged_details
        except Exception:
            await conn.rollback()
            raise


# ---------------- Phase 14：剩余 CRM 写边界 ----------------
# 说明：SQL 与 6003 原实现逐字一致；多表写入在同一连接内一次 commit。
# 6003 原有的 `_ensure_customer_contact_states()` 建表/补列守卫不在此重复，
# 因为 6001 与 6003 共用同一数据库，表结构已由既有部署保证。

async def ensure_recipient_state(phone: str, recipient: str) -> bool:
    """为客户补共享业务员关系与状态，并同步 new_client（原 6003 同名函数）。"""
    async with get_db_connection() as conn:
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                from repositories.crm_state_write_repository import ensure_contact_and_sync
                await ensure_contact_and_sync(cur, phone, recipient)
            await conn.commit()
            return True
        except Exception:
            await conn.rollback()
            raise


async def disable_ai_state(phone: str, recipient: str) -> None:
    """AI 状态置 0（原 6003 `customer_owner_repository.disable_ai_state`）。"""
    async with get_db_connection() as conn:
        try:
            async with conn.cursor() as cur:
                from repositories.crm_state_write_repository import disable_ai_state as _disable
                await _disable(cur, phone, recipient)
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise


async def force_ai_state(phone: str, recipient: str) -> None:
    """AI 状态强制置 1（原 6003 `customer_owner_repository.force_ai_state`）。"""
    async with get_db_connection() as conn:
        try:
            async with conn.cursor() as cur:
                from repositories.crm_state_write_repository import force_ai_state as _force
                await _force(cur, phone, recipient)
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise


async def insert_highseas(phone_number: str, recipient: str) -> bool:
    """客户进入公海（原 6003 `customer_repository.insert_highseas`）。"""
    async with get_db_connection() as conn:
        try:
            async with conn.cursor() as cur:
                await cur.execute(
                    "INSERT INTO highseas (phone_number, recipient) "
                    "VALUES (%s, %s)", (phone_number, recipient))
            await conn.commit()
            return True
        except Exception:
            await conn.rollback()
            raise


async def insert_customer_record(phone_number: str, recipient: str,
                                 pushname=None, state: int = 0,
                                 country=None) -> bool:
    """插入 customers 记录（原 6003 同名函数，已存在则跳过）。

    Phase 15.7：先 SELECT 的“存在即跳过”在并发下仍可能撞唯一键。
    MySQL 1062（重复键）等价于“客户已存在”，按成功返回 True，不 rollback、
    不向上抛；其它异常保持原样（rollback 后抛出）。
    """
    phone = (phone_number if phone_number.endswith("@c.us")
             else phone_number + "@c.us")
    if pushname:
        pushname = str(pushname)[:70]
    if recipient:
        recipient = str(recipient)[:15]
    async with get_db_connection() as conn:
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT id FROM customers WHERE phone_number = %s", (phone,))
                if await cur.fetchone():
                    print(f"客户已存在于customers表，跳过: {phone}")
                    return True
                from repositories.crm_customer_write_repository import insert_customer_full
                await insert_customer_full(cur, phone, recipient, pushname, state, country)
            await conn.commit()
            return True
        except aiomysql.IntegrityError as e:
            if e.args and e.args[0] == 1062:
                # 并发插入：另一个请求已经创建了同一 phone_number，视为已存在。
                print(f"客户已存在（唯一键冲突 1062），按已存在处理: {phone}")
                return True
            await conn.rollback()
            raise
        except Exception:
            await conn.rollback()
            raise


async def update_state_by_phone(state: int, phone: str,
                                recipient: Optional[str] = None) -> bool:
    """按业务员更新客户状态（原 6003 同名函数，多表一次 commit）。"""
    async with get_db_connection() as conn:
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                if recipient:
                    from repositories.crm_state_write_repository import set_state_follow
                    await set_state_follow(cur, phone, recipient, state)
                    from repositories.crm_sales_write_repository import (
                        update_state_follow_recipient)
                    await update_state_follow_recipient(cur, phone, recipient, state)
                    from repositories.crm_customer_write_repository import (
                        update_state_and_recipient)
                    await update_state_and_recipient(cur, phone, state, recipient)
                else:
                    from repositories.crm_sales_write_repository import update_state_follow_phone
                    await update_state_follow_phone(cur, phone, state)
                    from repositories.crm_customer_write_repository import set_state_follow
                    await set_state_follow(cur, phone, state)
                    # 客户级状态变更后，按业务员的旧状态必须清掉；
                    # 否则掉公海后客户仍留在原业务员的页签里（COALESCE 读到旧值）。
                    from repositories.crm_state_write_repository import (
                        clear_recipient_state_follow)
                    await clear_recipient_state_follow(cur, phone)
            await conn.commit()
            return True
        except Exception:
            await conn.rollback()
            raise


async def insert_sales_record(phone_number: str, pushname: str,
                              recipient: str, state: int) -> bool:
    """插入 sales 记录（原 6003 同名函数）。"""
    phone_number = phone_number + "@c.us"
    conversation_id = phone_number + "+" + recipient
    record_time = datetime.now()
    async with get_db_connection() as conn:
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                from repositories.crm_sales_write_repository import insert_record_with_state
                await insert_record_with_state(
                    cur, phone_number, conversation_id, record_time,
                    recipient, pushname, state)
            await conn.commit()
            return True
        except Exception:
            await conn.rollback()
            raise



