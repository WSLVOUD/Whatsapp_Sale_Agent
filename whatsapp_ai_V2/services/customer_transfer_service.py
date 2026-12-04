"""客户交接（销售归属变更）Service。

Phase 21 §6.2：把「交接」这类跨表业务用例从 Repository 移到 Service 层。
Repository 只保留单表数据访问；本模块负责：

* 参数校验；
* 跨表写入顺序；
* 单连接、单 commit、异常 rollback；
* 结果汇总（每张表影响行数）。

行为与迁移前的 ``crm_write_repository.transfer_customer`` **逐条一致**，
包括 SQL 顺序、new_client 同步失败忽略、错误信息截断 200 字符。
"""
from __future__ import annotations

from common_func.db_infra import get_db_connection


class CustomerTransferService:
    def __init__(self, connection_factory=None):
        self._connection_factory = connection_factory

    def _connect(self):
        return (self._connection_factory or get_db_connection)()

    async def transfer_customer(self, phone: str, new_recipient: str,
                                state: int = 0) -> dict:
        """把客户交接给新的主业务员。返回每张表的影响行数。"""
        phone = (phone or "").strip()
        new_recipient = (new_recipient or "").strip()
        if not phone or not new_recipient:
            return {"ok": False, "error": "phone / recipient 不能为空"}

        result = {"ok": True, "phone": phone, "recipient": new_recipient,
                  "state": state, "customers": 0, "sales_deleted": 0, "sales": 0,
                  "contacts_deleted": 0, "states_deleted": 0, "states": 0,
                  "highseas_deleted": 0}

        async with self._connect() as conn:
            try:
                async with conn.cursor() as cur:
                    # ① 主负责人 + 状态
                    from repositories.crm_customer_write_repository import transfer_owner
                    await transfer_owner(cur, phone, new_recipient, int(state))
                    result["customers"] = cur.rowcount

                    # ② sales：先读出旧负责人的客户资料/项目信息（交接后原行会被删掉）
                    from repositories.crm_sales_write_repository import (
                        delete_other_recipients, update_state_follow_by_recipient,
                        insert_transfer_record, read_transfer_info,
                        fill_transfer_info_if_empty)
                    carried = await read_transfer_info(cur, phone)

                    await delete_other_recipients(cur, phone, new_recipient)
                    result["sales_deleted"] = cur.rowcount

                    await cur.execute(
                        "SELECT id FROM sales WHERE phone_number=%s AND recipient=%s "
                        "LIMIT 1", (phone, new_recipient))
                    row = await cur.fetchone()
                    if row:
                        await update_state_follow_by_recipient(
                            cur, phone, new_recipient, int(state))
                    else:
                        await insert_transfer_record(
                            cur, phone, new_recipient, int(state))
                    result["sales"] = cur.rowcount

                    # ②-1 把资料带到新负责人名下（只补空），并写入客户级 client_infos，
                    #      否则捞起别人手上的客户后，右侧「客户资料/项目信息」会变空。
                    await fill_transfer_info_if_empty(
                        cur, phone, new_recipient,
                        carried["user_info"], carried["project_info"])
                    from repositories.customer.legacy_client_repository import (
                        merge_transfer_info)
                    await merge_transfer_info(
                        cur, phone, carried["user_info"], carried["project_info"])
                    result["info_carried"] = 1 if (carried["user_info"] or
                                                   carried["project_info"]) else 0

                    # ③ 不记录次业务员：清空协同表
                    await cur.execute(
                        "DELETE FROM customer_contacts WHERE phone_number=%s", (phone,))
                    result["contacts_deleted"] = cur.rowcount

                    # ③-1 只把新主负责人补回来：customer_contacts 也是「谁能看到这个客户」
                    # 的依据（6001 客户列表对非管理员用 EXISTS customer_contacts 过滤），
                    # 清空后不补会让捞起人在 6001「客户管理」里看不到自己刚捞起的客户。
                    from repositories.crm_state_write_repository import relink_main_contact
                    await relink_main_contact(cur, phone, new_recipient)

                    # ④ 清掉所有人的 AI 状态，只给新业务员留一行（AI 默认关闭）
                    from repositories.crm_state_write_repository import (
                        reset_states_for_transfer, reset_new_client_ai)
                    result["states_deleted"] = await reset_states_for_transfer(
                        cur, phone, new_recipient)
                    result["states"] = cur.rowcount

                    # ⑤ 公海记录清掉，避免被第二个人再领一次
                    await cur.execute(
                        "DELETE FROM highseas WHERE phone_number=%s", (phone,))
                    result["highseas_deleted"] = cur.rowcount

                    # ⑥ 老表 new_client 同步（n8n 仍然读它）
                    try:
                        await reset_new_client_ai(cur, phone)
                    except Exception as _ne:
                        print(f"[交接] 同步 new_client 失败（忽略）: {_ne}")

                await conn.commit()
            except Exception as e:
                await conn.rollback()
                print(f"[交接] 失败: {type(e).__name__}: {e}")
                return {"ok": False, "error": str(e)[:200]}
        return result
