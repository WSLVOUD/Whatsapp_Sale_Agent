"""Phase 13 · 客户身份数据 Repository（只读查询）。

从 `common_func/client_data.py` 的 `query_client_by_phone` / `query_card_by_phone`
中迁出的 SQL；身份判定逻辑仍留在原 Service/兼容入口，本层只做数据访问。
"""
from __future__ import annotations

from typing import Optional

import aiomysql

from common_func.db_infra import get_db_connection


class CustomerIdentityRepository:
    async def get_latest_client_info(self, phone_number: str) -> Optional[dict]:
        """client_infos 中该号码最新一条（按 time 降序）。"""
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT phone_number, chat_history, user_info, project_info, time "
                    "FROM client_infos WHERE phone_number = %s "
                    "ORDER BY time DESC LIMIT 1",
                    (phone_number,),
                )
                return await cursor.fetchone()

    async def get_card(self, phone_number: str) -> Optional[dict]:
        """new_client 中的名片与 AI 状态（历史兼容表）。"""
        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT phone_number, business_card, ai_state "
                    "FROM new_client WHERE phone_number = %s",
                    (phone_number,),
                )
                return await cursor.fetchone()
