"""客户画像/项目详情（Phase 7：从 agent_runtime/executor 拆出）。"""
import asyncio
import hashlib
import json
import os
import re

import httpx
from fastapi import Query

from agent_runtime.prompts.manager import PROMPTS
from services.agent_data_service import AgentDataService as _AgentData
from config.settings import load_settings
from agent_runtime.refresh_state import _PROFILE_REFRESH_INFLIGHT  # noqa: E402

async def impl_project_info_cn(ChatID: str = Query(..., description="客户号码")):
    """
    项目详情中文版（CRM 展示用）。
    - 先查 client_info_cn 缓存；原文没变就直接返回
    - 变了就调模型翻译一次，写回缓存
    """
    try:
        import hashlib as _hl

        # ① 取英文原文（经 AgentDataService → Repository）
        try:
            src_text = await _AgentData().project_info_text(ChatID)
        except Exception as e:
            return {"status": "error", "message": f"read project_info failed: {e}"}

        if not src_text:
            return {"status": "empty", "data": None}

        src_hash = _hl.md5(src_text.encode("utf-8")).hexdigest()

        # ② 查缓存
        cached = None
        try:
            cached = await _AgentData().project_info_cn_cache(ChatID)
        except Exception:
            pass

        if cached and cached.get("src_hash") == src_hash and cached.get("project_info_cn"):
            return {"status": "success", "cached": True, "data": cached["project_info_cn"]}

        # ③ 翻译
        prompt = (
            "把下面这段英文的项目描述翻译成简体中文，用于内部业务员查看。\n"
            "要求：只输出译文，不要解释、不要加前后缀；保留数字和型号；专业术语用行业常用译法。\n\n"
            + src_text[:4000]
        )
        translated = ""
        try:
            base = load_settings().research.openai_api_base or "https://api.deepseek.com"
            key = load_settings().research.openai_api_key
            model = load_settings().skill.model
            async with get_async_http(60) as client:
                r = await client.post(
                    f"{base.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json={"model": model,
                          "messages": [{"role": "user", "content": prompt}],
                          "temperature": 0.2, "max_tokens": 4000},
                )
                r.raise_for_status()
                _msg = r.json()["choices"][0]["message"]
                translated = (_msg.get("content") or "").strip()
                if not translated:
                    # 推理模型（如 deepseek-v4-flash）可能把结果写进 reasoning_content
                    _rc = (_msg.get("reasoning_content") or "").strip()
                    _m = re.search(r"[\u4e00-\u9fff][\s\S]*$", _rc)
                    if _m:
                        translated = _m.group(0).strip()
                        print("[cn] content 为空，已从 reasoning_content 兜底")
        except Exception as e:
            print(f"[cn] 翻译失败: {e}")
            return {"status": "success", "cached": False, "data": src_text}   # 失败就返回原文

        if not translated:
            print("[cn] 翻译返回空，返回原文（不写缓存）")
            return {"status": "success", "cached": False, "data": src_text}

        # ④ 写缓存
        try:
            await _AgentData().save_project_info_cn(ChatID, translated, src_hash)
        except Exception as e:
            print(f"[cn] 写缓存失败: {e}")

        return {"status": "success", "cached": False, "data": translated}
    except Exception as e:
        return {"status": "error", "message": str(e)}


async def impl_get_customer_profile(
    ChatID: str = Query(..., description="客户号码"),
    recipient: str = Query("", description="当前业务账号"),
):
    """读取客户画像（CRM 右侧面板用）"""
    try:
        from agents_tools.skill_customer import (
            get_profile, load_index, need_refresh, analyze_customer,
        )

        # 画像过期（>REFRESH_MINUTES 没重判）就在后台重算一次。
        # 这样「客户聊几句就消失、超过 1 小时没回」这类规则，在没人聊天的时候也能生效。
        try:
            if await need_refresh(ChatID):
                if ChatID not in _PROFILE_REFRESH_INFLIGHT:
                    _PROFILE_REFRESH_INFLIGHT.add(ChatID)

                    async def _run(_ph=ChatID):
                        try:
                            await analyze_customer(_ph)
                        finally:
                            _PROFILE_REFRESH_INFLIGHT.discard(_ph)

                    asyncio.create_task(_run())
        except Exception as _e:
            print(f"[skill] 后台重判画像失败（忽略）: {_e}")

        prof = await get_profile(ChatID)
        if not prof:
            return {"status": "empty", "data": None}
        idx = load_index()
        info = (idx.get("types") or {}).get(prof.get("profile_type"), {})
        prof["type_name"] = info.get("name") or prof.get("profile_type")
        prof["confidence"] = float(prof.get("confidence") or 0)
        for k in ("updated_at",):
            if prof.get(k):
                prof[k] = str(prof[k])

        # 真实的"下次跟进时间"（followup_next 表，由跟踪反馈 Agent 排的）
        try:
            from services.followup_plan_service import get_next
            _nx = await get_next(ChatID, recipient) if recipient else None
            prof["next_followup_at"] = str(_nx.get("next_at")) if _nx and _nx.get("next_at") else ""
            prof["next_followup_reason"] = (_nx or {}).get("reason") or ""
        except Exception as _ne:
            print(f"[画像] 取下次跟进时间失败（忽略）: {_ne}")
            prof["next_followup_at"] = ""
            prof["next_followup_reason"] = ""

        # 公司背调里如果能查到「联系人在公司的职位」，带给前端显示在画像第一行
        try:
            _td = await _AgentData().company_research_table_data(ChatID)
            _row = {"table_data": _td} if _td else None
            _title = ""
            if _row and _row.get("table_data"):
                _td = _row["table_data"]
                if isinstance(_td, str):
                    _td = json.loads(_td)
                for _cell in (_td or []):
                    if (_cell.get("field") or "").strip() == "联系人在公司的职位":
                        _v = str(_cell.get("value") or "").strip()
                        # 只有真的查到才显示（"未找到…" 不算）
                        if _v and not _v.startswith("未找到"):
                            _title = _v
                        break
            prof["contact_title"] = _title
        except Exception as _te:
            print(f"[画像] 取职位失败（忽略）: {_te}")
            prof["contact_title"] = ""

        return {"status": "success", "data": prof}
    except Exception as e:
        return {"status": "error", "message": str(e)}


async def impl_analyze_profile_now(ChatID: str = Query(..., description="客户号码"),
                              force: int = Query(0, description="1=忽略最短间隔强制重判")):
    """
    客户每说一句话就重新分类画像（供 6001 在消息入库后调用，也供本地调试）

    · manual=1（业务员手动指定类型）→ 不动
    · 距离上次判定不足 REFRESH_MIN_SECONDS → 跳过（防止连发打爆模型）
    """
    try:
        from agents_tools.skill_customer import need_refresh, analyze_customer, get_profile

        if not force:
            if not await need_refresh(ChatID):
                return {"state": "skipped", "reason": "没有新消息或刚判过"}
        prof = await analyze_customer(ChatID, force=True)
        if not prof:
            return {"state": "failed", "message": "判定失败"}
        return {
            "state": "success",
            "profile_type": prof.get("profile_type"),
            "confidence": float(prof.get("confidence") or 0),
            "stage": prof.get("stage"),
        }
    except Exception as e:
        print(f"[画像] 实时重判失败: {type(e).__name__}: {e}")
        return {"state": "failed", "message": f"{type(e).__name__}: {e}"[:200]}


async def impl_list_profile_types():
    """20 类客户清单（CRM 画像面板手动改类型用）"""
    try:
        from agents_tools.skill_customer import load_index
        idx = load_index()
        items = [{"key": k, "name": (v or {}).get("name") or k,
                  "order": (v or {}).get("order") or 99}
                 for k, v in (idx.get("types") or {}).items()]
        items.sort(key=lambda x: x["order"])
        return {"state": "success", "data": items}
    except Exception as e:
        return {"state": "failed", "message": str(e)}


async def impl_set_customer_profile(
    ChatID: str = Query(..., description="客户号码"),
    profile_type: str = Query("", description="20 类之一的英文 key，空=不改"),
    stage: str = Query("", description="阶段"),
    concern: str = Query("", description="最关心"),
    risk: str = Query("", description="最大风险"),
    next_action: str = Query("", description="下一步"),
    manual: bool = Query(True, description="是否标记为人工指定"),
):
    """业务员手动修改客户画像（manual=1 后不再被 AI 覆盖）"""
    try:
        await _AgentData().save_customer_profile(
            ChatID, profile_type, stage, concern, risk, next_action,
            1 if manual else 0)
        return {"status": "success"}
    except Exception as e:
        return {"status": "error", "message": str(e)}

