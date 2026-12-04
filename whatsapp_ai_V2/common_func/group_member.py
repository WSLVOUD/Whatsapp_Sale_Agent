"""
群聊成员识别：把「群里的发送者号码」变成「名字 + 号码」

背景：
    群消息的 webhook 里，正文的发送人是 body.data.author（例如 8619854726884@c.us），
    但 UltraMsg 不给名字，CRM 里就分不清是谁在说话。
    UltraMsg 的 /contacts/contact 接口能查到该号码的 pushname，
    这里做一次带缓存的查询，把结果记进 group_members 表，避免每条消息都请求一次。
"""

import asyncio
import os
from datetime import datetime, timedelta
from typing import Optional

import aiomysql

ULTRAMSG_API = "https://api.ultramsg.com"

# 内存缓存：phone -> (display, expire_ts)
_CACHE = {}
_CACHE_TTL = 6 * 3600          # 6 小时
_CACHE_MAX = 5000


def _accounts() -> dict:
    """业务员账号 ``{name: (instance, token)}``。

    Phase 21 §4.3：Token 不再硬编码，统一由
    ``common_func.ultramsg_provider`` 从环境变量读取。凭证缺失的账号被跳过，
    查询时按「查不到名字」处理，不会带空 Token 发请求。
    """
    from common_func.ultramsg_provider import accounts as provider_accounts
    return provider_accounts()


def _bare(phone: str) -> str:
    return (phone or "").split("@")[0].strip()


TABLE_DDL = """
CREATE TABLE IF NOT EXISTS group_members (
  phone VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,
  name VARCHAR(120) NULL,
  pushname VARCHAR(120) NULL,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (phone)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


def _mem_get(phone: str) -> Optional[str]:
    item = _CACHE.get(phone)
    if not item:
        return None
    display, exp = item
    if exp < datetime.now().timestamp():
        _CACHE.pop(phone, None)
        return None
    return display


def _mem_put(phone: str, display: str):
    if len(_CACHE) > _CACHE_MAX:
        _CACHE.clear()
    _CACHE[phone] = (display, datetime.now().timestamp() + _CACHE_TTL)


async def _lookup_ultramsg(phone: str, recipient: str) -> tuple:
    """调 UltraMsg 查这个号码的名字，返回 (name, pushname)"""
    acc = _accounts().get((recipient or "").split(".")[0]) or _accounts().get(recipient)
    if not acc:
        # recipient 可能是 elian.zhu / ethan.dai 等，做一次宽松匹配
        for k, v in _accounts().items():
            if k.split(".")[0] == (recipient or "").split(".")[0]:
                acc = v
                break
    if not acc:
        return "", ""

    inst, token = acc
    url = f"{ULTRAMSG_API}/{inst}/contacts/contact"
    try:
        import aiohttp
        async with aiohttp.ClientSession() as s:
            async with s.get(url, params={"token": token, "chatId": phone},
                             timeout=aiohttp.ClientTimeout(total=6)) as r:
                if r.status != 200:
                    return "", ""
                data = await r.json()
        return (data.get("name") or "").strip(), (data.get("pushname") or "").strip()
    except Exception as e:
        print(f"[群成员] 查询 {phone} 失败: {e}")
        return "", ""


async def resolve_group_member(phone: str, recipient: str) -> str:
    """
    返回给 CRM 显示的字符串：优先 "名字 (号码)"，查不到就只用号码。
    """
    raw = (phone or "").strip()
    if not raw:
        return ""
    bare = _bare(raw)

    cached = _mem_get(bare)
    if cached:
        return cached

    name, pushname = "", ""
    try:
        from common_func.client_data import get_db_connection
        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(TABLE_DDL)
                await cur.execute(
                    "SELECT name, pushname, updated_at FROM group_members WHERE phone=%s",
                    (bare,))
                row = await cur.fetchone()
                if row and row.get("updated_at") and \
                        row["updated_at"] > datetime.now() - timedelta(days=7):
                    name, pushname = row.get("name") or "", row.get("pushname") or ""
    except Exception as e:
        print(f"[群成员] 读缓存失败（继续查接口）: {e}")

    if not (name or pushname):
        name, pushname = await _lookup_ultramsg(raw, recipient)
        if name or pushname:
            try:
                from common_func.client_data import get_db_connection
                async with get_db_connection() as conn:
                    async with conn.cursor() as cur:
                        await cur.execute(TABLE_DDL)
                        await cur.execute(
                            "INSERT INTO group_members (phone, name, pushname) VALUES (%s,%s,%s) "
                            "ON DUPLICATE KEY UPDATE name=VALUES(name), "
                            "pushname=VALUES(pushname), updated_at=NOW()",
                            (bare, name, pushname))
                        await conn.commit()
            except Exception as e:
                print(f"[群成员] 写缓存失败（忽略）: {e}")

    display_name = (pushname or name or "").strip()

    # 有些号码的「名字」其实就是它自己的号码（"+63 917 145 1683"），
    # 这种不算名字，只显示号码，避免出现 "639171451683 (639171451683)"。
    if display_name:
        digits_in_name = "".join(ch for ch in display_name if ch.isdigit())
        digits_bare = "".join(ch for ch in bare if ch.isdigit())
        if digits_in_name and digits_bare and digits_in_name.endswith(digits_bare[-8:]):
            display_name = ""
        elif display_name in (bare, "+" + bare):
            display_name = ""

    display = f"{display_name} ({bare})" if display_name else bare
    _mem_put(bare, display)
    return display
