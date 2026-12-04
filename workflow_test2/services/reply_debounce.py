"""客户连发多条时的「合并回复」闸门

问题：客户一次发 4 条消息，n8n 会调 4 次 AI 接口，AI 就回 4 条。
业务要求：等客户说完，一次性把所有点回答完。

做法（进程内）：
    每条请求进来先领一个序号，并刷新「最后活动时间」。
    然后一直等到「最后一条消息之后安静了 QUIET 秒」（默认 4 秒）才放行：
        · 客户在这 4 秒里又发消息 → 重新计时，继续等
        · 等待结束且自己是最新那条 → 放行，并告诉调用方这一批共几条
        · 自己不是最新那条 → 放弃，这一条不回
    最后那条请求一定会放行。调用方再根据 burst 条数把这一批消息显式列出来，
    让 AI 一条不漏地回答。

代价：单条消息的回复会晚 QUIET 秒，换来不会刷屏。
"""

import asyncio
import os
import time
from config.settings import load_settings

_D = load_settings().debounce
# 最后一条消息之后安静多久算「客户说完了」
QUIET_SECONDS = _D.quiet_seconds
# 最长等多久（防止客户一直发，永远不回）
MAX_WAIT_SECONDS = _D.max_wait_seconds
# 检查间隔（越小越灵敏，1 秒足够）
POLL_SECONDS = 0.5

# chat_id -> {"first": 起始序号, "last": 最新序号,
#             "start": 本批开始时间, "last_activity": 最后一条消息时间}
_state = {}
_lock = asyncio.Lock()

# 超过这个时间还没被放行的状态视为僵尸（请求被取消/n8n 超时断线），清掉
STALE_SECONDS = _D.stale_seconds


def _purge_stale(now=None):
    """清掉长时间没动静的状态，避免内存里堆僵尸条目导致后续请求误判。"""
    now = now or time.time()
    dead = [k for k, v in _state.items()
            if (now - v["last_activity"]) > STALE_SECONDS
            and (now - v["start"]) > STALE_SECONDS]
    for k in dead:
        _state.pop(k, None)
    if dead:
        print(f"[合并] 清理 {len(dead)} 条僵尸等待状态")


async def claim_slot(chat_id: str):
    """领取「由我来回复」的资格。

    返回 (是否放行, 这一批共有几条消息)。
    burst >= 2 表示客户连发了多条，调用方应把它们合并成一次回答。
    """
    if not chat_id:
        return True, 1

    now = time.time()
    async with _lock:
        _purge_stale(now)
        st = _state.get(chat_id)
        if st is None:
            st = {"first": 1, "last": 1, "start": now, "last_activity": now}
            _state[chat_id] = st
            my_seq = 1
        else:
            st["last"] += 1
            st["last_activity"] = now          # 有新消息 → 重新计时
            my_seq = st["last"]

    start = st["start"]
    try:
        while True:
            await asyncio.sleep(POLL_SECONDS)
            async with _lock:
                cur = _state.get(chat_id)
                if cur is None:
                    return False, 1
                quiet = time.time() - cur["last_activity"]
                is_latest = (cur["last"] == my_seq)
                over_max = (time.time() - cur["start"]) >= MAX_WAIT_SECONDS
            # 安静够了，而且我就是最后那条 → 放行
            if is_latest and (quiet >= QUIET_SECONDS or over_max):
                break
            # 等太久（客户一直在发）→ 最新那条强行放行
            if over_max and is_latest:
                break
    except asyncio.CancelledError:
        # 请求被取消（n8n 超时/断线）：把状态收干净，避免下一条消息被算成 burst=2
        async with _lock:
            cur = _state.get(chat_id)
            if cur is not None and cur["last"] == my_seq:
                _state.pop(chat_id, None)
        print(f"[合并] {chat_id} 等待被取消，已清理状态")
        raise

    async with _lock:
        cur = _state.get(chat_id)
        still_mine = (cur is not None and cur["last"] == my_seq)
        burst = (cur["last"] - cur["first"] + 1) if cur else 1
        if still_mine:
            # 轮到我了，清掉状态，下次对话重新计时
            _state.pop(chat_id, None)
        return still_mine, burst
