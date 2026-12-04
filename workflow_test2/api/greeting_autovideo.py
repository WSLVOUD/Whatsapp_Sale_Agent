"""
开场白后「客户不回消息」→ 自动发案例视频流程（覆盖全部业务员）

业务规则：
  · 计时起点：开场白（"Hello! Thank you for reaching out to iSEMC"）写进 conversations 之后
  · 2 分钟内客户回了消息        → 不发，走 n8n 原有逻辑（客户回复时它自己会发）
  · 2 分钟内业务员手动发过别的消息 → 不发（不抢人的活）
  · 2 分钟到，客户一条没回       → 自动发：
        文字  "Here are the videos to show you what we're all about"
        + 两个案例视频（和 /agents/video 完全一样）
  · 发完写一条 conversations 记录（ai: Here are the videos ...），
    n8n 的「是否发案例视频」节点看到这句就不会再发第二次

可调参数（.env）：
  GREETING_VIDEO_AUTOSEND=1            开关，0 关闭
  GREETING_VIDEO_DELAY_SECONDS=120     等多久（秒）
  GREETING_VIDEO_MAX_AGE_MINUTES=10    只看最近 N 分钟内的开场白（避免翻旧账）
  GREETING_VIDEO_SCAN_SECONDS=20       扫描间隔（秒）
  GREETING_VIDEO_GRACE_SECONDS=20      开场白后 N 秒内的出站消息属于开场流程，不算"接手"
"""
import asyncio
import os
from datetime import datetime

import aiomysql
import requests

from dbmysql.caozuo import get_db_connection
from services.ifp_video_service import is_ifp
from config.settings import load_settings

_G = load_settings().greeting

GREETING_MARK = "reaching out to iSEMC"
# IFP 账号（sam / OMNIAI）的开场白是另一句，必须一起认，否则 IFP 客户永远不会触发
GREETING_MARK_IFP = "reaching out to OMNIAI"
GREETING_MARKS = (GREETING_MARK, GREETING_MARK_IFP)
VIDEO_TEXT = "Here are the videos to show you what we're all about"
VIDEO_URLS = [
    "https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/8/165793/8102784b924e27379d2ed180dd300412",
    "https://s3.eu-central-1.amazonaws.com/ultramsgmedia/2026/8/165793/4c59a68eb49f84dea459783b4642a992",
]

AUTOSEND = _G.autosend
DELAY = _G.delay_seconds
MAX_AGE_MIN = _G.max_age_minutes
SCAN_SECONDS = _G.scan_seconds
# 开场流程自带的后续消息（第二句自我介绍、名片图片）都在开场白之后几秒内发出，
# 这段时间内的出站消息不算「业务员接手」。必须小于 DELAY。
GRACE_SECONDS = _G.grace_seconds

_task = None
_inflight = set()


def _account(recipient: str):
    """业务员 → UltraMsg 账号（和 /agents/video 用同一份配置）"""
    try:
        from agents_tools.sale_tool import CASE_VIDEO_ACCOUNTS
        return CASE_VIDEO_ACCOUNTS.get((recipient or "").strip())
    except Exception as e:
        print(f"[开场视频] 读账号失败: {e}")
        return None


def _outbox_greeting_allowed(phone: str, recipient: str) -> bool:
    import os
    if not _G.outbox_send_only:
        return False
    allow_phones = {x.strip() for x in _G.outbox_send_only_phones.split(",") if x.strip()}
    allow_recips = {x.strip() for x in _G.outbox_send_only_recipients.split(",") if x.strip()}
    return ((not allow_phones or phone in allow_phones)
            and (not allow_recips or recipient in allow_recips))


def _send_text(acc: dict, phone: str, text: str) -> bool:
    """经统一发送服务发开场文字（系统任务，不套 AI Gate）。"""
    from agents_tools.sale_tool import CASE_VIDEO_ACCOUNTS
    from services.async_utils import run_coro_sync as _run_coro_sync
    from services.message_send_service import MessageSendRequest, MessageSendService
    _recipient = next((r for r, a in CASE_VIDEO_ACCOUNTS.items()
                       if isinstance(a, dict) and a.get("instance_id") == acc.get("instance_id")), "")
    if not _recipient:
        print(f"[开场视频] 找不到 {acc.get('instance_id')} 对应业务员，跳过文字")
        return False
    _queued = _outbox_greeting_allowed(phone, _recipient)
    req = MessageSendRequest(
        phone=phone, recipient=_recipient, message_type="text", content=text,
        source="greeting_text", origin="greeting_autovideo", sender_type="system",
        action_id=f"greeting_text:{phone}",
        instance=acc.get("instance_id", ""),
        dispatch=("worker" if _queued else "inline"))

    async def _run():
        return await MessageSendService().send(req, instance=acc.get("instance_id", ""))

    try:
        res = _run_coro_sync(_run())
    except Exception as e:
        print(f"[开场视频] 文字发送失败 {phone}: {e}")
        return False
    if res.status == "queued":
        print(f"[开场视频] {phone} 文字已入 Outbox（未直发）")
        return True
    if res.status == "sent":
        print(f"[开场视频] 文字已发 {phone} ok:{res.provider_id}")
        return True
    print(f"[开场视频] 文字发送失败 {phone}: {res.status} {res.reason}")
    return False


def _send_videos(acc: dict, phone: str) -> None:
    from agents_tools.sale_tool import CASE_VIDEO_ACCOUNTS
    from services.async_utils import run_coro_sync as _run_coro_sync
    from services.message_send_service import MessageSendRequest, MessageSendService
    _recipient = next((r for r, a in CASE_VIDEO_ACCOUNTS.items()
                       if isinstance(a, dict) and a.get("instance_id") == acc.get("instance_id")), "")
    if not _recipient:
        print(f"[开场视频] 找不到 {acc.get('instance_id')} 对应业务员，跳过视频")
        return
    _queued = _outbox_greeting_allowed(phone, _recipient)
    sent_count = 0
    for i, url in enumerate(VIDEO_URLS):
        if i:
            import time
            time.sleep(2)
        req = MessageSendRequest(
            phone=phone, recipient=_recipient, message_type="video",
            media={"video": url, "filename": f"greeting_{i + 1}.mp4"},
            source="greeting_video",
            origin="greeting_autovideo", sender_type="system",
            action_id=f"greeting_video:{phone}:{i + 1}",
            instance=acc.get("instance_id", ""),
            dispatch=("worker" if _queued else "inline"))

        async def _run(_req=req):
            return await MessageSendService().send(
                _req, instance=acc.get("instance_id", ""))

        try:
            res = _run_coro_sync(_run())
        except Exception as e:
            print(f"[开场视频] 视频{i + 1} 发送失败 {phone}: {e}")
            continue
        if res.status == "queued":
            print(f"[开场视频] {phone} 视频{i + 1} 已入 Outbox（未直发）")
            sent_count += 1
        elif res.status == "sent":
            print(f"[开场视频] 视频{i + 1} 已发 {phone} ok:{res.provider_id}")
            sent_count += 1
        else:
            print(f"[开场视频] 视频{i + 1} 发送失败 {phone}: {res.status} {res.reason}")
    return sent_count


async def _record(phone: str, recipient: str, uow_factory=None) -> None:
    """写一条 conversations（AI 上下文）+ chat_history_archive（CRM 显示）

    Phase 34.9：两条 INSERT 在同一 `UnitOfWork` 内，成功才一起可见。
    """
    from dbmysql.unit_of_work import UnitOfWork

    def _new_uow():
        return UnitOfWork(get_db_connection)

    chat = f"ai: {VIDEO_TEXT}"          # conversations 用带前缀的规范格式
    archive_chat = VIDEO_TEXT            # archive 存纯文本，避免模型把它当前缀抄走
    try:
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "INSERT INTO conversations (phone_number, chat, time, role, recipient) "
                    "VALUES (%s, %s, NOW(), 'ai', %s)", (phone, chat, recipient))
                await cur.execute(
                    "INSERT INTO chat_history_archive "
                    "(conversation_id, phone_number, recipient, chat, role, message_time) "
                    "VALUES (%s, %s, %s, %s, 'ai', NOW())",
                    (f"{phone}+{recipient}", phone, recipient, archive_chat))
            await uow.commit()
    except Exception as e:
        print(f"[开场视频] 写记录失败（忽略）: {e}")


async def _human_takeover(cur, phone: str, greeting_time) -> str:
    """开场白之后有没有「真的业务员接手」。返回 skip 原因，没有接手返回 ''。

    判断顺序：
      1. 已知开场后续文案（开场白本身 / 自我介绍 / 名片链接 / 视频说明）→ 跳过；
      2. `outbound_origin` 里该条消息登记为 origin='ai'（±5 秒）→ AI 发的，跳过；
      3. 其余才算业务员接手。
    IFP 的第二句是模型生成的（"OMNIAI is a manufacturer…"），文案不固定，
    只靠白名单会把 IFP 客户全部误判成“业务员已接手”，视频永远不发。
    """
    await cur.execute(
        "SELECT chat, message_time FROM chat_history_archive "
        "WHERE phone_number=%s AND role<>'user' "
        "  AND message_time > %s + INTERVAL %s SECOND LIMIT 20",
        (phone, greeting_time, GRACE_SECONDS))
    rows = await cur.fetchall() or []
    for r in rows:
        c_txt = (r.get("chat") or "").strip()
        if not c_txt:
            continue
        if GREETING_MARK in c_txt or GREETING_MARK_IFP in c_txt:
            continue
        if c_txt.startswith("I am "):
            continue
        if c_txt.startswith("http") and "ultramsgmedia" in c_txt:
            continue
        if "Here are the videos" in c_txt:
            continue
        try:
            await cur.execute(
                "SELECT 1 AS hit FROM outbound_origin "
                "WHERE phone_number=%s AND origin='ai' "
                "  AND ABS(TIMESTAMPDIFF(SECOND, created_at, %s)) <= 5 LIMIT 1",
                (phone, r.get("message_time")))
            if await cur.fetchone():
                continue
        except Exception as e:
            print(f"[开场视频] origin 查询失败（按接手处理）: {type(e).__name__}: {e}")
        return "业务员已接手"
    return ""


async def _handle(phone: str, greeting_time: datetime) -> None:
    """对一条开场白做判断，必要时发视频"""
    if phone in _inflight:
        return
    _inflight.add(phone)
    try:
        skip = None
        recipient = ""
        async with get_db_connection() as c:
            async with c.cursor(aiomysql.DictCursor) as cur:
                # ① 客户有没有回话（archive 最权威，实时）
                #    业务要求：客户回了也照样发视频（回复路径会先发一次，这里是兜底）。
                #    是否已发过由 send_ifp_video 内部（ifp_video_log）判断，重复不会重发。
                await cur.execute(
                    "SELECT 1 FROM chat_history_archive WHERE phone_number=%s AND role='user' "
                    "AND message_time > %s LIMIT 1", (phone, greeting_time))
                replied = bool(await cur.fetchone())
                if replied:
                    print(f"[开场视频] {phone} 客户已回复，仍按规则补发一次视频（若没发过）")

                # ② 业务员有没有在这期间「真的接手」发过消息
                #    开场白后面紧跟着的是第二句（"I am Johnny..." / IFP 的
                #    "OMNIAI is a manufacturer…"）和名片图片，都是开场流程自带的，
                #    不能算“业务员接手”，否则永远跳过。
                #    判断顺序：
                #      1) 已知的开场白后续文案（自我介绍 / 名片链接 / 视频说明）→ 跳过；
                #      2) 该条消息在 outbound_origin 里登记过 origin='ai'（±5 秒）→ 是 AI 发的，跳过；
                #      3) 其余 → 业务员接手。
                #    第 2 条是关键：IFP 的第二句是模型生成的，文案不固定，
                #    只靠白名单会把 IFP 客户全部误判成“业务员已接手”（11-29 17:13 就是这样）。
                if not skip:
                    skip = await _human_takeover(cur, phone, greeting_time)

                # ③ 视频是不是**真的**发过了
                #    旧判断看的是那句说明文字（"Here are the videos..."），
                #    但说明文字是单独一条消息：只要它发出去了、视频发送又失败，
                #    这个客户就会被永久标记成“视频已发过”，再也不会补发
                #    （2026-11-30 06:08 就是这样：说明发了，视频抛 ImportError）。
                #    现在只认真正的视频记录：文件名 greeting_*.mp4，或那两个视频地址。
                if not skip:
                    await cur.execute(
                        "SELECT 1 FROM chat_history_archive WHERE phone_number=%s "
                        "AND message_time >= %s "
                        "AND (filename LIKE %s OR chat = %s OR chat = %s) LIMIT 1",
                        (phone, greeting_time, "greeting_%", VIDEO_URLS[0], VIDEO_URLS[1]))
                    if await cur.fetchone():
                        skip = "视频已发过"

                # ④ 群聊/频道不处理 + 找归属业务员
                if not skip:
                    if phone.endswith("@g.us") or phone.endswith("@newsletter"):
                        skip = "群聊/频道"
                    else:
                        await cur.execute(
                            "SELECT recipient FROM customers WHERE phone_number=%s LIMIT 1", (phone,))
                        recipient = ((await cur.fetchone()) or {}).get("recipient") or ""

        if skip:
            print(f"[开场视频] 跳过 {phone}（{skip}）")
            return
        # ===== 硬闸门：AI 已关或已被人工接管 → 不发开场视频 =====
        # 以前只靠"业务员消息"启发式判断；接管标记出现后必须直接停。
        try:
            from services.crm_state_service import CrmStateService
            _state = CrmStateService()
            if int(await _state.ai_state(phone, recipient) or 0) != 1:
                print(f"[开场视频] 跳过 {phone}（ai_state=0）")
                return
            if await _state.is_taken_over(phone, recipient):
                print(f"[开场视频] 跳过 {phone}（人工接管）")
                return
        except Exception as _ge:
            print(f"[开场视频] 闸门检查失败（保守跳过）: {type(_ge).__name__}: {_ge}")
            return
        acc = _account(recipient)
        if not acc:
            print(f"[开场视频] 跳过 {phone}（找不到业务员账号 recipient={recipient!r}）")
            return

        # ===== IFP 账号：只发 1 个视频（主链路是 2 个）=====
        if is_ifp(recipient):
            try:
                from services.ifp_video_service import send_ifp_video
                r = await send_ifp_video(phone, acc["instance_id"], acc["ultramsg_token"],
                                         recipient=recipient, reason="开场2分钟没回复")
                print(f"[开场视频] IFP 客户 {phone} → {r.get('state')}")
            except Exception as _ie:
                print(f"[开场视频] IFP 发送失败 {phone}: {_ie}")
            _inflight.discard(phone)
            return

        print(f"[开场视频] {phone} 开场白已过 {DELAY}s 无回复 → 自动发案例视频（业务员 {recipient}）")
        # 先发视频，成功后再发那句说明：
        # 反过来的话，一旦视频这一步失败，客户只会看到「Here are the videos…」却没有视频，
        # 而且说明文字会被记进 conversations，把这条客户永久标记成“视频已发过”。
        sent_count = await asyncio.to_thread(_send_videos, acc, phone)
        if not sent_count:
            print(f"[开场视频] {phone} 视频一个都没发出去，保留这一条等下一轮重试")
            return
        from services.unified_send_service import send_via_unified
        ok, _info = await send_via_unified(phone, VIDEO_TEXT, source="greeting_autovideo")
        if not ok:
            print(f"[开场视频] {phone} 说明文字发送失败: {_info}")
    except Exception as e:
        print(f"[开场视频] 处理 {phone} 失败（忽略）: {e}")
    finally:
        _inflight.discard(phone)


async def scan_once(dry_run: bool = False) -> list:
    """扫一遍：找到「开场白已过 N 秒、且还没发视频」的客户"""
    hits = []
    try:
        async with get_db_connection() as c:
            async with c.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT phone_number, MAX(time) AS gtime FROM conversations "
                    "WHERE role='ai' AND (chat LIKE %s OR chat LIKE %s) "
                    "  AND time BETWEEN NOW() - INTERVAL %s MINUTE AND NOW() - INTERVAL %s SECOND "
                    "GROUP BY phone_number",
                    (f"%{GREETING_MARK}%", f"%{GREETING_MARK_IFP}%", MAX_AGE_MIN, DELAY))
                rows = await cur.fetchall()
    except Exception as e:
        print(f"[开场视频] 扫描失败: {e}")
        return hits

    for r in rows:
        hits.append(r)
        if dry_run:
            print(f"[开场视频][dry-run] 候选 {r['phone_number']} 开场白时间 {r['gtime']}")
            continue
        await _handle(r["phone_number"], r["gtime"])
    return hits


async def _ensure_lease(acquire_fn, sleep_fn=None, retry_seconds: float = 10.0) -> str:
    """抢跨主机租约：抢不到就等，绝不因为一次失败就永久退出。

    `acquire` 失败返回的是**空字符串**（不是 None），所以必须用 `if not owner` 判断。
    以前这里是 `if not owner: return`，只要重启时上一个进程的租约还没过期
    （TTL 300 秒），新进程就再也不发开场视频了 —— 2026-11-27 18:04 就是这样停摆的。
    """
    sleep_fn = sleep_fn or asyncio.sleep
    while True:
        owner = await acquire_fn()
        if owner:
            return owner
        print(f"[开场视频] 等待其它实例释放租约，{retry_seconds:.0f} 秒后重试")
        await sleep_fn(retry_seconds)


async def _loop():
    from services.task_lease import acquire, renew, release
    owner = await _ensure_lease(
        lambda: acquire("greeting_autovideo", ttl_seconds=300))
    print(f"[开场视频] 已启动：延迟 {DELAY}s，扫描间隔 {SCAN_SECONDS}s")
    try:
        while True:
            if not await renew("greeting_autovideo", owner, ttl_seconds=300):
                print("[开场视频] 租约失效，停止")
                return
            try:
                if AUTOSEND:
                    await scan_once()
            except Exception as e:
                print(f"[开场视频] 循环异常（忽略）: {e}")
            await asyncio.sleep(SCAN_SECONDS)
    finally:
        await release("greeting_autovideo", owner)


def start():
    """由 app.py 的 lifespan 调用"""
    global _task
    if not AUTOSEND:
        print("[开场视频] 开关关闭（GREETING_VIDEO_AUTOSEND=0），不启动")
        return
    if _task is None or _task.done():
        try:
            from services.task_lock import acquire
            if not acquire("greeting_autovideo"):
                print("[开场视频] 已有实例持有锁，跳过启动")
                return
        except Exception as e:
            print(f"[开场视频] 任务锁不可用，跳过启动: {e}")
            return
        _task = asyncio.create_task(_loop())
