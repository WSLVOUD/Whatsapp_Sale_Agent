"""Durable ingress endpoint: persist webhook event + canonical message before ACK.

This endpoint does NOT trigger AI. It is safe to shadow next to the legacy path.

Phase 17.3：抽出 `ingest_payload()` 供 HTTP 与磁盘 spool 补偿共用；
新增 `/db/durable_fallback`（n8n durable_shadow 失败分支调用）：把事件写入
本机磁盘 spool，MySQL 恢复后由补偿 worker 重放，避免"影子失败被静默忽略"。
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Request, Query, Depends
from fastapi.responses import JSONResponse
import aiomysql
from api.internal_auth import require_internal_token
from common_func import webhook_guard
from config.settings import load_settings

from common_func.client_data import get_db_connection
from common_func.reliability import normalize_event, canonical_payload

db_durable_router = APIRouter(prefix="/db", tags=["message-reliability"])


async def ingest_payload(payload: dict) -> dict:
    """把一条 Provider 事件写入 inbox（与 HTTP 入口完全相同的 SQL/事务）。

    成功返回结果字典；数据库失败向上抛异常（调用方决定 503 或 spool 重试）。
    """
    if not isinstance(payload, dict):
        raise ValueError("invalid_payload")

    norm = normalize_event(payload)
    # 客户表情（reaction）不是聊天消息：单独更新目标消息，不写 inbox_messages，
    # 否则会把原消息的 provider_msg_id 当成新消息覆盖正文。
    if str(norm.get("event_type") or "") == "message_reaction":
        from common_func.reaction_ingest import handle_reaction
        reaction = await handle_reaction(payload)
        return {
            "persisted": True,
            "duplicate": False,
            "event_type": "message_reaction",
            "event_key": norm["event_key"],
            "reaction": reaction,
        }
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                """
                INSERT IGNORE INTO inbox_events
                  (event_key, event_type, instance, provider_msg_id, chat_id,
                   correlation_id, payload, status)
                VALUES (%s,%s,%s,%s,%s,%s,%s,'received')
                """,
                (
                    norm["event_key"], norm["event_type"], norm["instance"],
                    norm["provider_msg_id"], norm["chat_id"], norm["correlation_id"],
                    canonical_payload(norm),
                ),
            )
            duplicate = cur.rowcount == 0
            if duplicate:
                await cur.execute(
                    "SELECT id, status FROM inbox_events WHERE event_key=%s LIMIT 1",
                    (norm["event_key"],),
                )
                event_row = await cur.fetchone() or {}
                event_id = event_row.get("id")
            else:
                event_id = cur.lastrowid

            await cur.execute(
                """
                INSERT INTO inbox_messages
                  (instance, provider_msg_id, chat_id, recipient, direction,
                   message_type, content, media_url, provider_timestamp, raw_payload)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON DUPLICATE KEY UPDATE
                  chat_id=VALUES(chat_id),
                  recipient=COALESCE(VALUES(recipient), recipient),
                  direction=IF(VALUES(direction)='unknown', direction, VALUES(direction)),
                  message_type=IF(VALUES(message_type)='unknown', message_type, VALUES(message_type)),
                  content=COALESCE(VALUES(content), content),
                  media_url=COALESCE(VALUES(media_url), media_url),
                  provider_timestamp=COALESCE(VALUES(provider_timestamp), provider_timestamp)
                """,
                (
                    norm["instance"], norm["provider_msg_id"], norm["chat_id"],
                    norm["recipient"] or None, norm["direction"],
                    norm["message_type"], norm["content"] or None,
                    norm["media_url"] or None, norm["provider_timestamp"],
                    canonical_payload(norm),
                ),
            )
            await cur.execute(
                "SELECT id FROM inbox_messages WHERE instance=%s AND provider_msg_id=%s LIMIT 1",
                (norm["instance"], norm["provider_msg_id"]),
            )
            message_row = await cur.fetchone() or {}
        await conn.commit()

    return {
        "persisted": True,
        "duplicate": bool(duplicate),
        "event_id": event_id,
        "message_id": message_row.get("id"),
        "correlation_id": norm["correlation_id"],
        "direction": norm["direction"],
        "event_type": norm["event_type"],
        "event_key": norm["event_key"],
    }


@db_durable_router.post("/durable_event", dependencies=[Depends(require_internal_token)])
async def durable_event(request: Request):
    _cfg = load_settings().webhook
    _headers = getattr(request, "headers", {}) or {}
    _client = getattr(request, "client", None)
    _key = getattr(_client, "host", "unknown") if _client else "unknown"
    _ok, _why = webhook_guard.verify_request(_headers, _key, _cfg)
    if not _ok:
        return JSONResponse({"persisted": False, "error": _why},
                            status_code=429 if _why == "rate_limited" else 401)
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"persisted": False, "error": "invalid_json"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"persisted": False, "error": "invalid_payload"}, status_code=400)

    try:
        return await ingest_payload(payload)
    except Exception as e:
        # Fail closed: never tell the provider "persisted" when the DB failed.
        # Phase 16 · P1（缺陷 8）：n8n 节点 onError=continueRegularOutput 会吞掉 503，
        # 6001 无法阻止下游继续；至少留下可告警日志，便于对账补偿。
        print(f"[durable] 持久化失败（返回 503，n8n 可能继续下游）: "
              f"{type(e).__name__}: {e}")
        return JSONResponse(
            {"persisted": False, "duplicate": False, "error": f"{type(e).__name__}: {e}"[:300]},
            status_code=503,
        )


@db_durable_router.post("/durable_fallback", dependencies=[Depends(require_internal_token)])
async def durable_fallback(request: Request):
    """n8n durable_shadow 失败分支的补偿入口（本地磁盘 spool）。

    不依赖 MySQL/Redis：即使 durable_event 因数据库不可用失败，也能先落盘；
    MySQL 恢复后由补偿 worker 重放。返回 202 表示已持久接收。
    """
    from common_func import durable_spool

    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"accepted": False, "error": "invalid_json"}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"accepted": False, "error": "invalid_payload"}, status_code=400)

    try:
        event_key = normalize_event(payload)["event_key"]
        row = durable_spool.append(payload, event_key)
    except Exception as e:
        print(f"[durable-fallback] 落盘失败: {type(e).__name__}: {e}")
        return JSONResponse(
            {"accepted": False, "error": f"{type(e).__name__}: {e}"[:300]},
            status_code=503)

    return JSONResponse(
        {"accepted": True, "event_key": event_key,
         "spooled": row.get("status") == "pending"},
        status_code=202)


@db_durable_router.get("/durable_fallback/status")
async def durable_fallback_status():
    from common_func import durable_spool
    return {"ok": True, **durable_spool.stats()}


@db_durable_router.post("/durable_fallback/requeue", dependencies=[Depends(require_internal_token)])
async def durable_fallback_requeue(event_key: str = Query(..., min_length=1)):
    """DLQ 显式恢复入口（人工/运维脚本调用）。"""
    from common_func import durable_spool
    ok = durable_spool.requeue(event_key)
    return {"ok": ok, "event_key": event_key}


@db_durable_router.get("/messages_since")
async def messages_since(
    after_id: int = Query(0, ge=0),
    phone: str = Query(""),
    recipient: str = Query(""),
    limit: int = Query(200, ge=1, le=500),
):
    """Cursor-based read for reconnect/backfill; stable archive id order."""
    try:
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                sql = ("SELECT id, phone_number, recipient, role, chat, filename, "
                       "message_time, msgid, client_id, quoted_msgid, quoted_sender, "
                       "quoted_text, revoked, reaction FROM chat_history_archive WHERE id > %s")
                params = [after_id]
                if phone:
                    sql += " AND phone_number=%s"
                    params.append(phone)
                if recipient:
                    sql += " AND recipient=%s"
                    params.append(recipient)
                sql += " ORDER BY id ASC LIMIT %s"
                params.append(limit)
                await cur.execute(sql, params)
                rows = await cur.fetchall()
    except Exception as e:
        return JSONResponse({"ok": False, "error": f"{type(e).__name__}: {e}"[:300]}, status_code=503)
    for r in rows:
        if r.get("message_time") is not None:
            r["message_time"] = r["message_time"].isoformat()
    return {
        "ok": True,
        "messages": rows,
        "next_cursor": rows[-1]["id"] if rows else after_id,
    }
