"""告警/对话分析功能（Phase 7：从 agent_runtime/executor 拆出）。"""
import asyncio
import json
import os
import re

import httpx
from fastapi import Query

from agent_runtime.llm.factory import get_client, get_async_http
from agent_runtime.llm.client import chat as llm_chat
from config.settings import load_settings


def _research():
    return load_settings().research

from agent_runtime.prompts.manager import (  # noqa: F401
    PROMPTS, build_hint_prompt, build_alert_prompt, build_summary_prompt,
)
from services.agent_data_service import AgentDataService as _AgentData

# Phase 34 修复：本模块从 executor 拆出时漏了这个缓存变量，
# 导致 `/agents/alert_hint` 一带 question 就 NameError（500）。
# 只在本进程内缓存「同一句原话」的提示，避免重复调用模型。
_alert_hint_cache: dict = {}

def has_ai_response(input_text: str) -> bool:
    """检测 input 中是否包含 ai: 或 AI： 等形式的回复"""
    pattern = r'[Aa][Ii][：:]'
    return bool(re.search(pattern, input_text))


async def impl_list_alerts(recipient: str = Query(..., min_length=1, description="业务账号"),
                      include_resolved: bool = Query(False),
                      limit: int = Query(100)):
    """CRM 顶部「AI提醒」按钮拉取列表"""
    from agents_tools.sale_tool import get_ai_alerts
    rows = await get_ai_alerts(recipient=recipient, include_resolved=include_resolved, limit=limit)
    return {"status": "success", "count": len(rows), "data": rows}


async def impl_mark_alert_resolved(id: int = Query(..., description="提醒ID")):
    """点「已处理」把提醒消掉"""
    from agents_tools.sale_tool import resolve_ai_alert
    ok = await resolve_ai_alert(id)
    return {"status": "success" if ok else "failed"}


async def impl_mark_all_alerts_resolved(recipient: str = Query(
        ..., min_length=1, description="业务账号")):
    """一键清除当前业务员名下所有未处理提醒。"""
    from agents_tools.alert_tools import resolve_all_ai_alerts
    n = await resolve_all_ai_alerts(recipient)
    return {"status": "success", "resolved": int(n or 0)}


async def impl_alert_hint(phone: str = Query(..., description="客户号码"),
                     recipient: str = Query(..., min_length=1, description="业务账号"),
                     question: str = Query("", description="客户原话")):
    """
    给一条提醒生成「业务员需要回答什么」的一句话（20 字内）。

    和 /alerts/analyze 的区别：那个是整段对话的总体分析；这个是**针对这一句原话**，
    所以列表里每条提醒显示自己的那一句，不会所有提醒都显示同一段内容。
    """
    q = (question or "").strip()
    q = re.sub(r"^\s*(user|ai|assistant)\s*:\s*", "", q, flags=re.I).strip()
    if not q:
        return {"status": "success", "hint": ""}

    key = f"{recipient}|{phone}|{q}"
    if key in _alert_hint_cache:
        return {"status": "success", "hint": _alert_hint_cache[key]}

    prompt = build_hint_prompt(q)

    def sync_call():
        resp = llm_chat(get_client(),
            model=_research().summary_model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=60,
        )
        return (resp.choices[0].message.content or "").strip()

    try:
        hint = await asyncio.to_thread(sync_call)
        hint = hint.strip().strip('"').strip("“”").replace("\n", " ")[:40]
        _alert_hint_cache[key] = hint
        return {"status": "success", "hint": hint}
    except Exception as e:
        print(f"[AI提醒] 生成提示失败: {type(e).__name__}: {e}")
        return {"status": "failed", "hint": "", "message": str(e)}


def _strip_role_prefix(txt: str) -> str:
    t = (txt or "").strip()
    if t.startswith("user:"):
        t = t[5:].strip()
    elif t.startswith("ai:"):
        t = t[3:].strip()
    return t


async def _load_dialog_lines(phone: str, recipient: str, limit: int = 20):
    """取这个客户最近的对话，返回 ['客户: ...', 'AI: ...']"""
    return await _AgentData().dialog_lines(phone, recipient, limit)


async def _llm_json(prompt: str, max_tokens: int = 600) -> dict:
    """
    调模型并要求返回 JSON。
    用项目里已验证的 contexter（OpenAI 兼容客户端）+ deepseek-chat，
    并显式要求 response_format=json_object，避免模型把 JSON 混在解释文字里导致解析失败。
    解析失败会抛异常，由调用方决定怎么展示（绝不假装成功）。
    """
    def sync_call():
        resp = llm_chat(get_client(), 
            model=_research().summary_model,
            messages=[
                {"role": "system",
                 "content": "你只输出 JSON 对象，不要任何解释文字，不要 markdown 代码块。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
        )
        return resp.choices[0].message.content or ""

    text = (await asyncio.to_thread(sync_call)).strip()
    text = text.replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    # 兜底：从文字里抠出第一个 {...}
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            pass
    raise ValueError(f"模型没有返回合法 JSON：{text[:150]}")


async def impl_alert_summary(phone: str = Query(..., description="客户号码"),
                        recipient: str = Query(..., min_length=1, description="业务账号"),
                        ai: bool = Query(True, description="是否用 AI 生成精简总结")):
    """这个客户与 AI 的聊天总结（给图片2的悬浮框最上面用）"""
    lines = await _load_dialog_lines(phone, recipient, 20)
    summary = ""
    if ai and lines:
        try:
            summary = await _summarize_dialog(lines)
        except Exception as e:
            print(f"[AI提醒] 总结失败: {e}")
    return {"status": "success", "phone": phone, "summary": summary, "lines": lines}


async def impl_alert_analyze(phone: str = Query(..., description="客户号码"),
                        recipient: str = Query(..., min_length=1, description="业务账号"),
                        alert_id: int = Query(0, description="提醒ID（可选，用于缓存）")):
    """
    一次性返回两样东西（给悬浮框用）：
      summary: 这个客户与 AI 聊天的精简总结
      issues : 需要人工介入的问题列表（不是客户原话，是 AI 提炼的）
    """
    lines = await _load_dialog_lines(phone, recipient, 20)
    if not lines:
        return {"status": "success", "phone": phone,
                "summary": "（暂无对话记录）", "issues": [], "groups": []}

    # 这个客户当前未处理的提醒（面板里会按「哪条提醒 → 哪些问题」分组显示）
    _alerts = []
    try:
        _alerts = await _AgentData().unresolved_alerts(phone, recipient, 6)
    except Exception as _ae:
        print(f"[AI提醒] 读取提醒列表失败（忽略）: {_ae}")

    dialog = "\n".join(lines[-16:])
    _alert_lines = "\n".join(
        f"- 提醒#{a['id']}（{str(a.get('created_at'))[:16]}）："
        f"客户原话「{_strip_role_prefix(a.get('question') or '')[:80]}」"
        for a in _alerts) or "（这个客户没有未处理提醒）"

    prompt = build_alert_prompt(_alert_lines, dialog)
    llm_failed = False
    try:
        data = await _llm_json(prompt, max_tokens=600)
    except Exception as e:
        print(f"[AI提醒] 分析失败: {type(e).__name__}: {e}")
        data = {"summary": "（分析失败）", "issues": []}
        llm_failed = True

    summary = (data.get("summary") or "").strip()
    if not summary:
        # 模型没给总结（JSON 解析失败或返回空）→ 单独再要一次纯文本总结
        try:
            summary = await _summarize_dialog(lines)
        except Exception as _se:
            print(f"[AI提醒] 二次总结失败: {type(_se).__name__}: {_se}")
            summary = ""
    if not summary:
        summary = "（AI 暂时没能生成总结，请直接在聊天记录里查看）"
        llm_failed = True
    raw_issues = data.get("issues") or []
    if isinstance(raw_issues, str):
        raw_issues = [raw_issues]

    # 兼容两种返回：纯字符串（老格式）或 {alert_id, text}（新格式）
    issues = []          # 只要文字，保持老前端能用
    issue_pairs = []     # [(alert_id, text)]
    for it in raw_issues:
        if isinstance(it, dict):
            txt = str(it.get("text") or "").strip()
            try:
                aid = int(it.get("alert_id") or 0)
            except Exception:
                aid = 0
        else:
            txt = str(it).strip()
            aid = 0
        if not txt:
            continue
        issues.append(txt)
        issue_pairs.append((aid, txt))
    issues = issues[:6]

    # 按提醒分组：哪条提醒 → 哪几个问题
    _valid_ids = [a["id"] for a in _alerts]
    groups = []
    for a in _alerts:
        mine_issues = [t for (aid, t) in issue_pairs if aid == a["id"]]
        groups.append({
            "alert_id": a["id"],
            "created_at": str(a.get("created_at") or ""),
            "question": _strip_role_prefix(a.get("question") or "")[:300],
            "issues": mine_issues,
        })
    # 模型给的 alert_id 对不上（或没给）→ 挂到第一条提醒上，避免问题丢失
    orphan = [t for (aid, t) in issue_pairs if aid not in _valid_ids]
    if orphan:
        if groups:
            groups[0]["issues"].extend(orphan)
        else:
            groups.append({"alert_id": 0, "created_at": "", "question": "",
                           "issues": orphan})

    # 兜底：提醒都处理完了、但分析仍指出问题 → 也要能显示出来
    if not groups and issues:
        groups = [{"alert_id": 0, "created_at": "", "question": "",
                   "issues": issues}]

    # ⚠️ 这里以前会自动把该客户的提醒标记为「已处理」（LLM 判断没问题时）。
    #    结果：只要点开顶部「AI提醒」，列表里的每条都会跑一次 analyze，
    #    红点和消息就自己消失了，业务员根本没点「已处理」。
    #    现在改为：只做分析，不动数据库；提醒必须由业务员手动点「✓ 已处理」才消失。

    # 顺便缓存进 ai_alert.summary，下次列表能直接看到
    if alert_id and summary:
        try:
            await _AgentData().update_alert_summary(
                int(alert_id), phone, recipient, summary)
        except Exception as e:
            print(f"[AI提醒] 缓存总结失败: {e}")

    return {"status": "success", "phone": phone, "summary": summary,
            "issues": issues, "groups": groups, "failed": llm_failed}


async def _summarize_dialog(lines: list) -> str:
    """调模型把对话精简成 2-3 句中文总结"""
    import httpx
    api_key = _research().openai_api_key
    base = _research().openai_api_base or "https://api.deepseek.com/v1"

    dialog = "\n".join(lines[-14:])
    prompt = build_summary_prompt(dialog)

    async with get_async_http(60) as client:
        resp = await client.post(
            f"{base.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": _research().summary_model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.3,
                "max_tokens": 400,
            },
        )
        if resp.status_code != 200:
            print(f"[AI提醒] 总结接口返回 {resp.status_code}: {resp.text[:200]}")
            return ""
        data = resp.json()
        try:
            out = (data["choices"][0]["message"]["content"] or "").strip()
        except Exception as pe:
            print(f"[AI提醒] 总结解析失败: {pe} | {str(data)[:200]}")
            return ""
        if not out:
            print(f"[AI提醒] 总结返回空 | {str(data)[:200]}")
        return out

