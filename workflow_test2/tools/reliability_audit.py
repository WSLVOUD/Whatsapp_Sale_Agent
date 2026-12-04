"""Read-only reliability audit for the WhatsApp CRM.

Checks durable ingress, worker leases, Outbox states, AI runs, and
canonical -> legacy projection gaps. It never sends messages.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime

import pymysql
from dotenv import load_dotenv


TEST_CHATS = {
    x.strip()
    for x in os.getenv("RELIABILITY_TEST_CHATS", "8619926823167@c.us").split(",")
    if x.strip()
}
_TEST_PLACEHOLDERS = ",".join(["%s"] * len(TEST_CHATS))

DB = dict(
    host=os.environ["WORKFLOW_DB_HOST"],
    port=int(os.environ["WORKFLOW_DB_PORT"]),
    user=os.environ["WORKFLOW_DB_USER"],
    password=os.environ["WORKFLOW_DB_PASSWORD"],
    database=os.environ["WORKFLOW_DB_NAME"],
    charset="utf8mb4",
    cursorclass=pymysql.cursors.DictCursor,
    autocommit=True,
)


def scalar(cur, sql, args=()):
    cur.execute(sql, args)
    row = cur.fetchone()
    return list(row.values())[0] if row else 0


def redis_metrics() -> dict:
    """离线队列与幂等计数（Redis）。Redis 不可用时只记录错误，不影响审计。"""
    out = {
        "pending_batches": 0,
        "queued_messages": 0,
        "oldest_batch_ttl_sec": -1,
        "idem_reuse_total": 0,
        "error": "",
    }
    try:
        import redis
        r = redis.Redis(
            host=os.getenv("REDIS_HOST", "127.0.0.1"),
            port=int(os.getenv("REDIS_PORT", "6379")),
            db=int(os.getenv("REDIS_DB", "0")),
            password=os.getenv("REDIS_PASSWORD", ""),
            socket_connect_timeout=1, socket_timeout=2, decode_responses=True)
        batches = list(r.scan_iter("offline_batch:*", count=500))
        queues = list(r.scan_iter("offline_queue:*", count=500))
        out["pending_batches"] = len(batches)
        out["queued_messages"] = sum(int(r.llen(k) or 0) for k in queues)
        ttls = [r.ttl(k) for k in batches[:200]]
        ttls = [int(t) for t in ttls if t is not None and int(t) >= 0]
        out["oldest_batch_ttl_sec"] = min(ttls) if ttls else -1
        out["idem_reuse_total"] = int(r.get("reliability:metric:outbox_idem_reuse") or 0)
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"[:120]
    return out


def main() -> int:
    conn = pymysql.connect(**DB)
    cur = conn.cursor()
    report = {"ts": datetime.now().isoformat(timespec="seconds"), "critical": []}

    report["inbox"] = {
        "received_old": scalar(cur, "SELECT COUNT(*) FROM inbox_events WHERE status='received' AND received_at < NOW() - INTERVAL 10 MINUTE"),
        "processing_expired": scalar(cur, "SELECT COUNT(*) FROM inbox_events WHERE status='processing' AND lease_until < NOW(3)"),
        "failed": scalar(cur, "SELECT COUNT(*) FROM inbox_events WHERE status='failed'"),
        "dlq": scalar(cur, "SELECT COUNT(*) FROM inbox_events WHERE status='dlq'"),
    }
    report["outbox"] = {
        "pending_old": scalar(cur, f"SELECT COUNT(*) FROM outbox_messages WHERE status='pending' AND created_at < NOW() - INTERVAL 5 MINUTE AND chat_id NOT IN ({_TEST_PLACEHOLDERS})", tuple(TEST_CHATS)),
        "failed": scalar(cur, f"SELECT COUNT(*) FROM outbox_messages WHERE status='failed' AND chat_id NOT IN ({_TEST_PLACEHOLDERS})", tuple(TEST_CHATS)),
        "unknown": scalar(cur, f"SELECT COUNT(*) FROM outbox_messages WHERE status='unknown' AND chat_id NOT IN ({_TEST_PLACEHOLDERS})", tuple(TEST_CHATS)),
        "accepted_no_provider_id": scalar(cur, f"SELECT COUNT(*) FROM outbox_messages WHERE status='accepted' AND (provider_msg_id IS NULL OR provider_msg_id='') AND chat_id NOT IN ({_TEST_PLACEHOLDERS})", tuple(TEST_CHATS)),
        # 新增：重试队列积压 / 领取后卡死 / UNKNOWN 年龄 / 最老待发任务
        "retry_wait_due": scalar(cur, f"SELECT COUNT(*) FROM outbox_messages WHERE status='retry_wait' AND (next_attempt_at IS NULL OR next_attempt_at <= NOW(3)) AND chat_id NOT IN ({_TEST_PLACEHOLDERS})", tuple(TEST_CHATS)),
        "sending_stale": scalar(cur, f"SELECT COUNT(*) FROM outbox_messages WHERE status IN ('sending','inline_sending') AND lease_until IS NOT NULL AND lease_until < NOW() - INTERVAL 10 MINUTE AND chat_id NOT IN ({_TEST_PLACEHOLDERS})", tuple(TEST_CHATS)),
        "unknown_old": scalar(cur, f"SELECT COUNT(*) FROM outbox_messages WHERE status='unknown' AND unknown_since IS NOT NULL AND unknown_since < NOW() - INTERVAL 30 MINUTE AND chat_id NOT IN ({_TEST_PLACEHOLDERS})", tuple(TEST_CHATS)),
        "oldest_pending_sec": int(scalar(cur, f"SELECT COALESCE(MAX(TIMESTAMPDIFF(SECOND, created_at, NOW())),0) FROM outbox_messages WHERE status IN ('pending','retry_wait') AND chat_id NOT IN ({_TEST_PLACEHOLDERS})", tuple(TEST_CHATS)) or 0),
    }
    cur.execute("SELECT status, COUNT(*) AS n FROM outbox_messages GROUP BY status")
    report["outbox"]["by_status"] = {r["status"]: int(r["n"]) for r in cur.fetchall()}
    _bs = report["outbox"]["by_status"]
    _sent = _bs.get("accepted", 0) + _bs.get("delivered", 0) + _bs.get("read", 0)
    _delivered = _bs.get("delivered", 0) + _bs.get("read", 0)
    _failed = _bs.get("failed", 0)
    report["outbox"]["delivery"] = {
        "accepted": _bs.get("accepted", 0),
        "delivered": _bs.get("delivered", 0),
        "read": _bs.get("read", 0),
        "delivered_rate": round(_delivered / _sent, 4) if _sent else 0.0,
        "read_rate": round(_bs.get("read", 0) / _sent, 4) if _sent else 0.0,
        "failed_rate": round(_failed / (_sent + _failed), 4) if (_sent + _failed) else 0.0,
    }

    # 对账检查点（Phase 3）：失败会话与落后时间
    report["reconcile"] = {
        "failing": scalar(cur, "SELECT COUNT(*) FROM reconcile_checkpoints WHERE fail_count > 0"),
        "stale_success": scalar(cur, "SELECT COUNT(*) FROM reconcile_checkpoints WHERE last_success_at IS NULL OR last_success_at < NOW() - INTERVAL 2 HOUR"),
        "pending_pages": scalar(cur, "SELECT COUNT(*) FROM reconcile_checkpoints WHERE page_no > 0"),
        "max_fail_count": int(scalar(cur, "SELECT COALESCE(MAX(fail_count),0) FROM reconcile_checkpoints") or 0),
    }
    report["offline"] = redis_metrics()

    report["ai"] = {        "running_old": scalar(cur, "SELECT COUNT(*) FROM ai_runs WHERE status='running' AND created_at < NOW() - INTERVAL 10 MINUTE"),
    }
    # synthetic unknown ids cannot be matched by msgid; match by chat content/time.
    _unk_missing = 0
    cur.execute(f"""
        SELECT m.chat_id, m.content, m.media_url, m.created_at
        FROM inbox_messages m
        LEFT JOIN chat_history_archive a
          ON a.msgid COLLATE utf8mb4_unicode_ci = m.provider_msg_id COLLATE utf8mb4_unicode_ci
        WHERE a.id IS NULL AND m.created_at > NOW() - INTERVAL 24 HOUR
          AND m.provider_msg_id LIKE 'unknown:%%'
          AND m.chat_id NOT IN ({_TEST_PLACEHOLDERS})
    """, tuple(TEST_CHATS))
    for _r in cur.fetchall():
        _chat = (_r.get("content") or _r.get("media_url") or "").strip()
        if not _chat:
            continue
        cur.execute("""
            SELECT chat FROM chat_history_archive
            WHERE phone_number=%s
              AND message_time BETWEEN DATE_SUB(%s, INTERVAL 10 MINUTE)
                                   AND DATE_ADD(%s, INTERVAL 10 MINUTE)
        """, (_r["chat_id"], _r["created_at"], _r["created_at"]))
        def _norm(v):
            return str(v or '').replace('\\n', '\n').replace('\r', '').strip()
        _want = _norm(_chat)
        if not any(_norm(a.get("chat")) == _want for a in cur.fetchall()):
            _unk_missing += 1

    report["projection"] = {
        "recent_missing": scalar(cur, f"""
            SELECT COUNT(*) FROM inbox_messages m
            LEFT JOIN chat_history_archive a
              ON a.msgid COLLATE utf8mb4_unicode_ci = m.provider_msg_id COLLATE utf8mb4_unicode_ci
            WHERE a.id IS NULL AND m.created_at > NOW() - INTERVAL 24 HOUR
              AND m.provider_msg_id NOT LIKE 'projection-live-%%'
              AND m.provider_msg_id NOT LIKE 'unknown:%%'
              AND m.chat_id NOT IN ({_TEST_PLACEHOLDERS})
        """, tuple(TEST_CHATS)),
        "unidentified": _unk_missing,
    }

    # 阈值：先用生产基线观测再调整，不要照搬固定数字（文档第 6 章）
    # durable worker 关闭时（当前生产配置），inbox_events 会持续堆积 received，
    # 这是预期行为，不应作为 critical 掩盖真正的问题。
    _durable_on = os.getenv("DURABLE_WORKER_ENABLED", "1") == "1"
    _inbox_limit = 5 if _durable_on else 10 ** 9
    _inbox_expired_limit = 1 if _durable_on else 10 ** 9

    THRESHOLDS = {
        ("outbox", "pending_old"): int(os.getenv("AUDIT_OUTBOX_PENDING_OLD", "5")),
        ("outbox", "sending_stale"): int(os.getenv("AUDIT_OUTBOX_SENDING_STALE", "1")),
        ("outbox", "unknown_old"): int(os.getenv("AUDIT_OUTBOX_UNKNOWN_OLD", "1")),
        ("outbox", "oldest_pending_sec"): int(os.getenv("AUDIT_OUTBOX_OLDEST_PENDING_SEC", "600")),
        ("inbox", "received_old"): int(os.getenv("AUDIT_INBOX_RECEIVED_OLD", str(_inbox_limit))),
        ("inbox", "processing_expired"): int(os.getenv("AUDIT_INBOX_PROCESSING_EXPIRED", str(_inbox_expired_limit))),
        ("inbox", "dlq"): int(os.getenv("AUDIT_INBOX_DLQ", "1")),
        ("reconcile", "failing"): int(os.getenv("AUDIT_RECONCILE_FAILING", "5")),
        ("reconcile", "stale_success"): int(os.getenv("AUDIT_RECONCILE_STALE", "60")),
        ("projection", "recent_missing"): int(os.getenv("AUDIT_PROJECTION_MISSING", "1")),
        ("ai", "running_old"): int(os.getenv("AUDIT_AI_RUNNING_OLD", "3")),
        ("offline", "queued_messages"): int(os.getenv("AUDIT_OFFLINE_QUEUED", "200")),
    }
    for (section, key), limit in THRESHOLDS.items():
        value = (report.get(section) or {}).get(key) or 0
        if isinstance(value, (int, float)) and value > limit:
            report["critical"].append(f"{section}.{key}={value}>{limit}")

    report["ok"] = not report["critical"]
    print(json.dumps(report, ensure_ascii=False, indent=2))
    conn.close()
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
