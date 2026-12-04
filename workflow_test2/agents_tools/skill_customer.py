"""
customer_analysis Skill 的工具实现（成交前 Agent 用）

包含：
  - load_index()          读 index.json
  - analyze_customer()    判定客户类型（调模型，写 customer_profile）
  - get_playbook()        取某一类的心法文本（带上限）
  - get_profile()         读缓存画像
  - record_first_contact() 建联 + sales_round（成交前首次接待时用）
  - build_skill_hint()    给 myteam.py 拼提示词用（核心入口）
"""
import json
import os
import pathlib
import re
from typing import Optional

try:
    import config as _config
    _local = pathlib.Path(__file__).resolve().parents[1] / "config"
    if _local.is_dir() and str(_local) not in _config.__path__:
        _config.__path__.insert(0, str(_local))
except Exception:
    pass
from config.settings import load_settings

_S = load_settings()

import httpx
from agents import function_tool

from dbmysql.caozuo import get_db_connection

# ==================== 路径 ====================
_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_DIR = os.path.join(_HERE, "docs", "skills", "customer_analysis")
PLAYBOOK_DIR = os.path.join(SKILL_DIR, "playbook")
INDEX_PATH = os.path.join(SKILL_DIR, "index.json")
PROMPT_PATH = os.path.join(SKILL_DIR, "analyze_prompt.txt")

MAX_PLAYBOOK_CHARS = 4000      # 单次注入上限
REFRESH_MSG_COUNT = 3          # 客户每新增 3 条消息重判一次画像
REFRESH_MINUTES = 30           # 旧规则用（保留兼容）
REFRESH_MIN_SECONDS = 15       # 两次重判之间的最短间隔（防止连发消息时打爆模型）

_index_cache = {"data": None, "mtime": 0}


def load_index() -> dict:
    """读 index.json（带 mtime 缓存，改了自动重载）"""
    try:
        mt = os.path.getmtime(INDEX_PATH)
        if _index_cache["data"] is None or mt != _index_cache["mtime"]:
            _index_cache["data"] = json.load(open(INDEX_PATH, encoding="utf-8"))
            _index_cache["mtime"] = mt
        return _index_cache["data"]
    except Exception as e:
        print(f"[skill] 读 index.json 失败: {e}")
        return {"meta": {}, "types": {}}


def get_playbook_text(type_key: str) -> str:
    """取某一类的心法文本，超过上限截断"""
    idx = load_index()
    info = (idx.get("types") or {}).get(type_key)
    if not info:
        return ""
    path = os.path.join(PLAYBOOK_DIR, info["file"])
    try:
        txt = open(path, encoding="utf-8").read().strip()
        if len(txt) > MAX_PLAYBOOK_CHARS:
            txt = txt[:MAX_PLAYBOOK_CHARS].rstrip() + "\n\n...（已截断）"
        return txt
    except Exception as e:
        print(f"[skill] 读 playbook 失败 {type_key}: {e}")
        return ""


async def get_profile(phone: str) -> Optional[dict]:
    """读画像缓存"""
    try:
        async with get_db_connection() as c:
            async with c.cursor(__import__("aiomysql").DictCursor) as cur:
                await cur.execute(
                    "SELECT * FROM customer_profile WHERE phone_number = %s LIMIT 1", (phone,))
                return await cur.fetchone()
    except Exception as e:
        print(f"[skill] 读画像失败: {e}")
        return None


async def _load_recent_dialog(phone: str, limit: int = 15) -> str:
    """取最近 N 条对话"""
    try:
        async with get_db_connection() as c:
            async with c.cursor(__import__("aiomysql").DictCursor) as cur:
                await cur.execute(
                    "SELECT role, chat FROM chat_history_archive "
                    "WHERE phone_number = %s ORDER BY id DESC LIMIT %s",
                    (phone, limit))
                rows = list(await cur.fetchall())
        rows = list(rows)
        rows.reverse()
        lines = []
        for r in rows:
            who = "customer" if (r.get("role") or "") == "user" else "sales"
            txt = re.sub(r"^(user|ai|assistant):\s*", "", (r.get("chat") or "").strip())
            if txt:
                lines.append(f"{who}: {txt[:400]}")
        return "\n".join(lines)
    except Exception as e:
        print(f"[skill] 读对话失败: {e}")
        return ""


async def _call_model(prompt: str) -> str:
    base = _S.research.openai_api_base or "https://api.deepseek.com"
    key = _S.research.openai_api_key
    model = _S.skill.model
    async with httpx.AsyncClient(timeout=90, trust_env=False) as client:
        r = await client.post(
            f"{base.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={"model": model, "messages": [{"role": "user", "content": prompt}],
                  # 800 太小：思考型模型（deepseek-v4-flash 带 reasoning）会先把 token
                  # 花在思考上，留给正文 JSON 的不够时 content 会是空的 → 画像生成失败
                  "temperature": 0.2,
                  "max_tokens": _S.skill.max_tokens},
        )
        r.raise_for_status()
        return (r.json()["choices"][0]["message"]["content"] or "").strip()


# ==================== 「客户不回了」规则 ====================
# 模型经常把"聊几句就消失"的客户判成「正在考虑的客户」，这里用规则兜底：
#   最后一条消息是我方发的（客户没回） + 已过 N 分钟 + 我方没让他等报价/pc → 判为「毫无回应的客户」
SILENCE_MINUTES = _S.skill.silence_minutes

# 我方说过这些 → 客户在等报价是合理的，不算"无回应"
_WAITING_WORDS = (
    "quotation", "quote", "proforma", "invoice", "calculat", "working on",
    "will send", "will share", "will revert", "will get back", "check with",
    "稍等", "等一下", "稍后", "算价格", "算一下", "报价", "整理", "马上发",
)


async def _silence_info(phone: str) -> dict:
    """
    返回 {minutes, last_role, has_waiting_hint, user_msg_count}
    minutes = 距最后一条消息过了多少分钟
    """
    try:
        from datetime import datetime as _dt

        async with get_db_connection() as c:
            async with c.cursor(__import__("aiomysql").DictCursor) as cur:
                await cur.execute(
                    "SELECT role, chat, message_time FROM chat_history_archive "
                    "WHERE phone_number = %s ORDER BY id DESC LIMIT 8", (phone,))
                rows = await cur.fetchall()
        if not rows:
            return {}
        last = rows[0]
        ts = last.get("message_time")
        minutes = None
        if ts:
            minutes = (_dt.now() - ts).total_seconds() / 60.0
        our_text = " ".join(
            re.sub(r"^(user|ai|assistant):\s*", "", (r.get("chat") or "")).lower()
            for r in rows if (r.get("role") or "") != "user")
        has_wait = any(w in our_text for w in _WAITING_WORDS)
        user_msgs = sum(1 for r in rows if (r.get("role") or "") == "user")
        return {"minutes": minutes, "last_role": (last.get("role") or ""),
                "has_waiting_hint": has_wait, "user_msg_count": user_msgs}
    except Exception as e:
        print(f"[skill] 沉默判定查询失败（忽略）: {e}")
        return {}


async def analyze_customer(phone: str, force: bool = False, dialog_text: str = "") -> dict:
    """
    判定客户类型并写 customer_profile。
    返回画像 dict（失败返回 {}）。
    """
    try:
        # 手动指定的不覆盖
        old = await get_profile(phone)
        if old and int(old.get("manual") or 0) == 1 and not force:
            print(f"[skill] {phone} 是业务员手动指定的画像，跳过自动判定")
            return old

        dialog = (dialog_text or "").strip()
        if not dialog:
            dialog = await _load_recent_dialog(phone, 15)
        if not dialog:
            print(f"[skill] {phone} 没有任何对话内容，跳过判定")
            return {}

        # 真实客户消息总数（用于判断「聊了多少条」）
        # 优先用传入的对话（测试页不写库），否则查 DB
        _real_user_msg_count = 0
        if dialog_text:
            _real_user_msg_count = len(re.findall(r"user\s*:", dialog_text))
            if dialog_text and "New message from the customer" not in dialog_text:
                _real_user_msg_count += 1
            if dialog_text and _real_user_msg_count == 0:
                _real_user_msg_count = 1
        if not _real_user_msg_count:
            try:
                async with get_db_connection() as _c0:
                    async with _c0.cursor(__import__("aiomysql").DictCursor) as _cur0:
                        await _cur0.execute(
                            "SELECT COUNT(*) AS c FROM chat_history_archive "
                            "WHERE phone_number = %s AND role = 'user'", (phone,))
                        _real_user_msg_count = int((await _cur0.fetchone() or {}).get("c") or 0)
            except Exception:
                pass

        tpl = open(PROMPT_PATH, encoding="utf-8").read()
        prompt = tpl.replace("{dialog}", dialog)
        raw = await _call_model(prompt)
        if not (raw or "").strip() or "{" not in raw:
            print("[skill] 判定返回空/无 JSON，重试一次")
            raw = await _call_model(prompt)

        m = re.search(r"\{[\s\S]*\}", raw)
        if not m:
            print(f"[skill] 判定返回不是 JSON: {raw[:120]}")
            # 失败也推进 msg_count，避免每个消息都重试（下一轮 3 条后再试）
            try:
                from services.agent_crm_service import AgentCrmService
                await AgentCrmService().update_customer_profile(
                    phone, msg_count=_real_user_msg_count)
            except Exception:
                pass
            return {}
        data = json.loads(m.group(0))

        type_key = str(data.get("type") or "").strip()
        idx = load_index()
        if type_key not in (idx.get("types") or {}):
            print(f"[skill] 未知类型 {type_key!r}，忽略")
            return {}

        # ---- 规则兜底：聊了几句就没回音、又没让他等报价 → 直接判「毫无回应的客户」----
        try:
            _si = await _silence_info(phone)
            if (_si and _si.get("minutes") is not None
                    and _si["minutes"] >= SILENCE_MINUTES
                    and _si.get("last_role") != "user"          # 最后一条是我方发的，客户没回
                    and not _si.get("has_waiting_hint")          # 我方没让他等报价
                    and _si.get("user_msg_count", 0) >= 1):
                _mins = int(_si["minutes"])
                if type_key != "silent":
                    print(f"[skill] {phone} 已 {_mins} 分钟无回复且未让其等待报价 → 由 {type_key} 改判 silent")
                type_key = "silent"
                data["confidence"] = max(float(data.get("confidence") or 0), 0.8)
                data["stage"] = data.get("stage") or "已沉默"
                data["reason"] = (f"客户最后一条消息之后已 {_mins} 分钟没有回复，"
                                  f"而且我方没有让他等待报价，按规则判定为「毫无回应」")
                data["next_action"] = (data.get("next_action")
                                       or "换个由头轻推一次；仍无回应就走破冰话术，或降低跟进优先级")
        except Exception as _e:
            print(f"[skill] 沉默规则应用失败（忽略）: {_e}")

        try:
            from services.agent_crm_service import AgentCrmService
            await AgentCrmService().update_customer_profile(
                phone, type_key, float(data.get("confidence") or 0),
                str(data.get("stage") or "")[:32],
                str(data.get("concern") or "")[:128],
                str(data.get("risk") or "")[:128],
                str(data.get("next_action") or "")[:255],
                str(data.get("reason") or "")[:500],
                _real_user_msg_count)
        except Exception as _pe:
            print(f"[skill] 画像写入失败（忽略）: {_pe}")
        print(f"[skill] {phone} 判定: {type_key} (conf={data.get('confidence')}) {data.get('reason','')[:60]}")
        return await get_profile(phone) or {}
    except Exception as e:
        print(f"[skill] 判定失败（不影响回复）: {e}")
        return {}


# 全部 20 类都启用（如需缩减，删掉对应的 key 即可）
ENABLED_PRE_DEAL = [
    "negotiating", "silent", "price_dissatisfied", "considering",
    "comparing_multiple", "comparing", "high_end", "acquaintance",
    "urgent_price", "bargaining", "budget_short", "no_trust",
    "late_payment", "grab_order", "burned_before", "ice_break",
    "close_push", "referred_elsewhere", "upsell", "referral",
]

SKILL_HINT_TEMPLATE = """## Customer profile (auto-analysed, read it before you reply)
Type: {type_name}
Confidence: {confidence}
Stage: {stage}
Concern: {concern}
Risk: {risk}
Next step suggested: {next_action}
Why: {reason}

## How to speak (this is OUR METHOD, not a script to copy)
The text below is our internal playbook for this kind of customer.
Learn the thinking, the order of the steps, the psychology behind it.
Then write YOUR OWN sentence. NEVER copy the sample sentences.
They are examples only, and they are in Chinese while the customer is not.

{playbook}

## Language rule (highest priority)
The playbook above is in Chinese, that is only for YOUR understanding.
ALWAYS reply in the language the customer writes in.
If the customer writes English, reply in English. Never send Chinese to an English customer.
"""


async def need_refresh(phone: str, dialog_text: str = "") -> bool:
    """
    判断画像是否需要重新判定。

    现在的规则（2026-11-27 定稿）：
      · 客户每新增 REFRESH_MSG_COUNT（默认 3）条消息 → 重判一次画像
      · 不够 3 条 → 不重判，避免每条消息都打模型
      · 手动指定类型（manual=1）→ 永不重判，业务员说了算
      · 保留一个最短间隔 REFRESH_MIN_SECONDS（默认 15 秒），防止连发几条时打爆模型
    """
    try:
        prof = await get_profile(phone)
        if not prof:
            return True
        if int(prof.get("manual") or 0) == 1:
            return False

        # 最短间隔：刚判过就等一会儿，避免客户连发 3 条打 3 次模型
        from datetime import datetime as _dt
        upd = prof.get("updated_at")
        if upd and (_dt.now() - upd).total_seconds() < REFRESH_MIN_SECONDS:
            return False

        # 当前客户消息数：优先用传入的对话（测试页不写库），否则查 DB
        import re as _re
        now_count = 0
        if dialog_text:
            now_count = len(_re.findall(r"user\s*:", dialog_text))
            now_count += 1        # 加上当前这条
        if not now_count:
            try:
                async with get_db_connection() as c:
                    async with c.cursor(__import__("aiomysql").DictCursor) as cur:
                        await cur.execute(
                            "SELECT COUNT(*) AS c FROM chat_history_archive "
                            "WHERE phone_number = %s AND role = 'user'", (phone,))
                        now_count = int((await cur.fetchone() or {}).get("c") or 0)
            except Exception:
                pass

        delta = now_count - int(prof.get("msg_count") or 0)
        if delta >= REFRESH_MSG_COUNT:
            print(f"[skill] 客户又说了 {delta} 条新消息（阈值 {REFRESH_MSG_COUNT}）→ 重新判定画像")
            return True
        return False
    except Exception as e:
        print(f"[skill] need_refresh 失败: {e}")
        return False

async def build_skill_hint(phone: str, allow_all: bool = False) -> str:
    """
    给 myteam.py 用：根据画像拼一段提示词。
    失败或未启用时返回空串（不影响原流程）。

    allow_all=True 给「跟踪反馈 Agent」用：跳过启用列表和置信度门槛，
    只要有画像就注入 —— 跟踪反馈阶段打法完全靠这份心法。
    """
    try:
        prof = await get_profile(phone)
        if not prof or not prof.get("profile_type"):
            return ""
        type_key = prof["profile_type"]
        if not allow_all and type_key not in ENABLED_PRE_DEAL:
            print(f"[skill] {type_key} 暂未启用，跳过注入")
            return ""
        conf = float(prof.get("confidence") or 0)
        if not allow_all and conf < 0.6:
            print(f"[skill] 置信度 {conf} < 0.6，跳过注入")
            return ""
        pb = get_playbook_text(type_key)
        if not pb:
            return ""
        idx = load_index()
        type_name = (idx.get("types") or {}).get(type_key, {}).get("name", type_key)
        hint = SKILL_HINT_TEMPLATE.format(
            type_name=type_name, confidence=conf,
            stage=prof.get("stage") or "", concern=prof.get("concern") or "",
            risk=prof.get("risk") or "", next_action=prof.get("next_action") or "",
            reason=prof.get("reason") or "", playbook=pb)
        print(f"[skill] 注入 {type_key} ({len(pb)} 字符 playbook)")
        return hint
    except Exception as e:
        print(f"[skill] 拼提示词失败: {e}")
        return ""


@function_tool
async def analyze_customer_tool(ChatID: str) -> str:
    """
    分析当前客户属于哪一类，返回画像（类型/阶段/关注点/风险/下一步）。
    成交前首次接待客户、或者客户态度明显变了的时候调用一次。
    """
    prof = await analyze_customer(ChatID)
    if not prof:
        return "暂时无法分析这个客户，按正常流程继续。"
    idx = load_index()
    name = (idx.get("types") or {}).get(prof.get("profile_type"), {}).get("name", prof.get("profile_type"))
    return (f"客户类型：{name}\n阶段：{prof.get('stage')}\n关注：{prof.get('concern')}\n"
            f"风险：{prof.get('risk')}\n下一步：{prof.get('next_action')}")


@function_tool
async def get_playbook_tool(profile_type: str) -> str:
    """
    取某一类客户的话术心法（仅供理解思路，禁止照抄示例句）。
    profile_type 用英文 key，例如 price_dissatisfied / comparing / budget_short。
    """
    txt = get_playbook_text(profile_type)
    if not txt:
        return "没有这个类型的心法。"
    return ("以下是心法，只学思路，禁止照抄示例句：\n\n" + txt)
