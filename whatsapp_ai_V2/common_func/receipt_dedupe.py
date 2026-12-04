"""Provider 回执去重（Phase 5 · Task 5.20；Phase 16 增强）。

设计：
- 去重键 = `sha256(instance|provider_msg_id|event_type)`；
- 表 `provider_receipt_events`（迁移 SQL 已提供，但**本阶段未执行 DDL**）；
- 表不存在（1146）时返回 `None`，调用方继续按"状态单调"规则处理，
  不因缺少去重表而丢回执；
- Phase 16 · P2：不再"一次 1146 就进程级永久关闭去重"，而是按
  `RECEIPT_DEDUPE_RECHECK_SECONDS`（默认 300s）定期重试，迁移补上后自动恢复；
- Phase 16 · P0：新增 `record_tx()`，让去重写入与状态更新可以放在**同一事务**里。
"""
import hashlib
import os
import time
from typing import Optional

import aiomysql

from common_func.client_data import get_db_connection
from config.settings import load_settings

_TABLE_RECHECK_SECONDS = float(load_settings().misc.receipt_dedupe_recheck_seconds)
# Phase 16：不是永久开关，只是"到点再试"的时间戳（monotonic 秒）
_table_missing_until = 0.0


def receipt_key(instance: str, provider_msg_id: str, event_type: str) -> str:
    raw = "|".join([(instance or "").strip(),
                    (provider_msg_id or "").strip(),
                    (event_type or "").strip().lower()])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _table_known_missing() -> bool:
    return time.monotonic() < _table_missing_until


def _mark_table_missing() -> None:
    global _table_missing_until
    _table_missing_until = time.monotonic() + _TABLE_RECHECK_SECONDS


def _is_table_missing(exc: BaseException) -> bool:
    return getattr(exc, "args", [None])[0] == 1146


async def record_tx(cur, instance: str, provider_msg_id: str,
                    event_type: str) -> Optional[bool]:
    """在调用方的事务/游标里写一条回执事件（不 commit）。

    返回：
      True  → 首次收到（应继续处理）
      False → 重复回执（应跳过副作用）
      None  → 去重表不可用 / 写入失败（调用方按原有逻辑继续）
    """
    if _table_known_missing() or not provider_msg_id or not event_type:
        return None
    key = receipt_key(instance, provider_msg_id, event_type)
    try:
        await cur.execute(
            "INSERT IGNORE INTO provider_receipt_events "
            "(event_key, instance, provider_msg_id, event_type) "
            "VALUES (%s,%s,%s,%s)",
            (key, instance or "", provider_msg_id[:191],
             (event_type or "")[:32]))
        return cur.rowcount == 1
    except Exception as e:
        if _is_table_missing(e):
            _mark_table_missing()
            print("[回执去重] provider_receipt_events 不存在，按状态单调规则处理"
                  f"（{int(_TABLE_RECHECK_SECONDS)}s 后重试）")
        else:
            print(f"[回执去重] 写入失败（忽略）: {type(e).__name__}")
        return None


async def record(instance: str, provider_msg_id: str,
                 event_type: str) -> Optional[bool]:
    """写入一条回执事件（自带连接/事务；兼容旧调用方）。

    返回：
      True  → 首次收到（应继续处理）
      False → 重复回执（应跳过副作用）
      None  → 去重表不可用（调用方按原有逻辑继续）
    """
    if _table_known_missing() or not provider_msg_id or not event_type:
        return None
    try:
        async with get_db_connection() as conn:
            async with conn.cursor() as cur:
                created = await record_tx(cur, instance, provider_msg_id, event_type)
            await conn.commit()
        return created
    except Exception as e:
        print(f"[回执去重] 记录失败（忽略）: {type(e).__name__}")
        return None
