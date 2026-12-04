"""跨进程的重复回复拦截（数据库版）

替代原来只在内存里的 12 秒窗口：
  · 服务重启、多 worker、主链路和 IFP 链路同时触发，都能挡住
  · 按「同客户 + 内容相似度」判断，模型换个标点也能识别
"""
import hashlib
import re
import time

from config.settings import load_settings
from dbmysql.repositories.connection_helpers import (
    DictCursor, get_autocommit_connection,
)

_D = load_settings().dedupe
WINDOW_SEC = _D.window_sec
SIMILARITY = _D.similarity

DDL = """
CREATE TABLE IF NOT EXISTS reply_dedupe (
  phone_number VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
  content_hash CHAR(32) NOT NULL,
  content      TEXT NOT NULL,
  created_at   DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (phone_number),
  KEY idx_time (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip().lower()


def _similar(a: str, b: str) -> float:
    import difflib
    return difflib.SequenceMatcher(None, _norm(a), _norm(b)).ratio()


_mem = {}          # 兜底：数据库不可用时用内存
_ready = False


async def _ensure():
    global _ready
    if _ready:
        return
    async with get_autocommit_connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(DDL)
    _ready = True


async def is_duplicate(phone: str, text: str) -> bool:
    """
    True = 刚刚发过（或高度相似），这次应当跳过。
    """
    if not phone or not text:
        return False

    h = hashlib.md5(_norm(text).encode("utf-8")).hexdigest()

    # 内存兜底先判（数据库连不上时也能挡）
    prev = _mem.get(phone)
    if prev and time.time() - prev["ts"] < WINDOW_SEC:
        if prev["hash"] == h or _similar(prev["text"], text) >= SIMILARITY:
            _mem[phone] = {"hash": h, "text": text, "ts": time.time()}
            return True

    dup = False
    try:
        await _ensure()
        async with get_autocommit_connection() as conn:
            async with conn.cursor(DictCursor) as cur:
                await cur.execute(
                    "SELECT content_hash, content, "
                    "TIMESTAMPDIFF(SECOND, created_at, NOW()) AS age "
                    "FROM reply_dedupe WHERE phone_number = %s", (phone,))
                row = await cur.fetchone()

                if row and row["age"] is not None and row["age"] < WINDOW_SEC:
                    if row["content_hash"] == h or _similar(row["content"], text) >= SIMILARITY:
                        dup = True

                if not dup:
                    from dbmysql.repositories.reply_dedupe_repository import upsert
                    await upsert(cur, phone, h, text)
    except Exception as e:
        print(f"[去重] 数据库不可用，退回内存判断: {type(e).__name__}: {e}")

    _mem[phone] = {"hash": h, "text": text, "ts": time.time()}
    return dup
