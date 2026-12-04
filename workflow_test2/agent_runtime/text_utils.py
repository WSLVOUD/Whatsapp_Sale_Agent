"""Agent Runtime 文本/排期辅助函数（Phase 21 §10.3）。

从 `agent_runtime/executor.py` 抽出的纯函数，职责单一、无数据库/网络访问：

* 中文占比检测（Skill 质量保障）
* STEP 话术块抽取（Malice 输出解析）
* 长文本自动分段兜底
* 计划步骤时间可见性（前端渲染规则）

`executor.py` 仅 re-export 这些名字，调用方与测试的导入路径保持不变。
"""
from __future__ import annotations

import re
from datetime import timedelta

# 超过这个长度、模型又没标 ||| 时，后端自己切一刀（保证长消息一定会分段）
AUTO_SPLIT_MIN_CHARS = 400
AUTO_SPLIT_MIN_PART = 120


def _plan_time_visible(row, rows) -> bool:
    """已发送步骤始终显示原时间；未发送步骤只在额度内时显示时间。"""
    if row.get("status") == "sent":
        return True
    t = row.get("send_at")
    if not t:
        return False
    start = t - timedelta(hours=36)
    earlier = sum(
        1 for x in rows
        if x.get("send_at") and start < x["send_at"] < t
        and x.get("status") != "cancelled")
    return earlier < 2


def _detect_cn_ratio(text: str) -> float:
    """中文字符占比"""
    if not text:
        return 0.0
    cn = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    letters = sum(1 for c in text if c.isalpha() or ("\u4e00" <= c <= "\u9fff"))
    return (cn / letters) if letters else 0.0


def _extract_step_blocks(text: str):
    """
    从生成的正文里抽取每个 STEP 的「英文原话」和「中文翻译」。

    正文格式（见 sale_team.Malice0 的 instructions）：
        ### STEP 1 — 标题
        中文：第一步——...
        "英文第一段"
        中文：「...」
        "英文第二段"
    返回 [(english, chinese), ...]，按 STEP 顺序
    """
    if not text:
        return []
    parts = re.split(r"(?im)^\s*#{0,4}\s*STEP\s*\d+\b", text)
    if len(parts) <= 1:
        return []
    out = []
    for seg in parts[1:]:
        # 去掉标题行（可能自带引号，例如 STEP 1 — kill the "sorry"）
        seg = seg.split("\n", 1)[1] if "\n" in seg else ""
        # 先把「中文：...」整行去掉，否则中文里的引号（如 把"不好意思"解开）
        # 会和英文引号配对错，导致英文段落被吞掉
        clean = "\n".join(
            ln for ln in seg.splitlines()
            if not re.match(r"^\s*中文[：:]", ln)
        )
        # 英文：引号里的整段（可能跨行）
        raw = re.findall(r'"([^"]{8,})"', clean, re.S)
        eng = []
        for e in raw:
            e = e.strip()
            if re.search(r"[\u4e00-\u9fff]", e):
                continue
            letters = sum(1 for ch in e if ch.isascii() and ch.isalpha())
            if letters < max(8, len(e) * 0.4):
                continue
            eng.append(re.sub(r"\s*\n\s*", "\n", e).strip())
        # 中文：优先取「」里的，其次 中文：xxx
        zh = re.findall(r"「([^」]{4,})」", seg)
        zh_plain = re.findall(r"^\s*中文[：:]\s*(.+)$", seg, re.M)
        chinese = " ".join([z.strip() for z in zh]) or " ".join(
            [z.strip() for z in zh_plain])
        if eng:
            out.append(("\n\n".join(eng), chinese.strip()))
    return out


def _auto_split_long_text(text: str) -> str:
    """
    模型忘了标 ||| 时的兜底：在句子边界把长文本切两段。

    只在满足全部条件时才切，宁可长一点，也不切断句子：
      · 长度 >= 400 字符
      · 本身不含 |||
      · 能找到「句号/问号/叹号 + 空格」或中文「。」作断点
      · 切完两段都 >= 120 字符
    """
    t = (text or "").strip()
    if not t or "|||" in t or len(t) < AUTO_SPLIT_MIN_CHARS:
        return text

    # 候选断点：英文句末符号后跟空格，或中文句号
    candidates = []
    for m in re.finditer(r"[.!?。！？]\s+|[。！？]", t):
        pos = m.end()
        if pos < AUTO_SPLIT_MIN_PART:
            continue
        if len(t) - pos < AUTO_SPLIT_MIN_PART:
            continue
        candidates.append(pos)
    if not candidates:
        return text

    # 选离「正中间」最近的那个断点，两段长度最均衡
    mid = len(t) / 2
    best = min(candidates, key=lambda p: abs(p - mid))
    head = t[:best].strip()
    tail = t[best:].strip()
    if not head or not tail:
        return text
    print(f"[话术] 长文本自动分段：{len(t)} 字符 → {len(head)} + {len(tail)}")
    return head + "|||" + tail


def _customer_last_lang(input_text: str) -> str:
    """粗略判断客户最近一条消息是英文还是中文"""
    msgs = re.findall(r"New message from the customer:\s*\n(.*?)(?:\n\s*Hint:|\Z)",
                      input_text, re.S)
    last = (msgs[-1].strip() if msgs else "")[:400]
    if not last:
        return "unknown"
    cn = sum(1 for c in last if "\u4e00" <= c <= "\u9fff")
    en = sum(1 for c in last if c.isascii() and c.isalpha())
    if cn > en * 0.5 and cn >= 3:
        return "zh"
    if en >= 5:
        return "en"
    return "unknown"


def _copied_from_playbook(reply: str, playbook_text: str, min_run: int = 18) -> str:
    """回应里有没有和 playbook 连续相同 >= min_run 字的片段"""
    if not reply or not playbook_text:
        return ""
    r = "".join(reply.split())
    pb = "".join(playbook_text.split())
    n = min(len(r), len(pb))
    for size in (40, 30, 24, min_run):
        if size > n:
            continue
        for i in range(0, len(r) - size + 1, 2):
            frag = r[i:i + size]
            if frag and frag in pb:
                return frag
    return ""


def _skill_quality_check(reply: str, input_text: str, playbook_text: str) -> dict:
    """返回 {"ok": bool, "issues": [...], "retry_hint": str}"""
    issues = []
    hint = ""

    cn_ratio = _detect_cn_ratio(reply)
    lang = _customer_last_lang(input_text)
    if lang == "en" and cn_ratio > 0.15:
        issues.append(f"language_mismatch(cn_ratio={cn_ratio:.2f}, customer=en)")
        hint += ("The customer writes in English, but your last reply contained Chinese. "
                 "Rewrite it fully in English. Never send Chinese to an English customer. ")

    if len(reply) > 600:
        issues.append(f"too_long({len(reply)} chars)")
        hint += ("Your last reply was too long for WhatsApp. Rewrite it in at most 2 short sentences. ")

    # 不再比对「话术心法」：回复只用一套提示词，心法只用于客户分类
    return {"ok": not issues, "issues": issues, "retry_hint": hint}


def _sync_steps_with_script(steps, script_text):
    """
    把计划步骤的正文换成正文里 STEP 的原话。

    为什么：模型在 PLAN 块里会「另写一版」话术，和正文 STEP 里的话对不上。
    这里以正文 STEP 为准（业务员看到的就是它），时间仍用 PLAN 块给的。
    只在 STEP 数量和计划步数一致、且每段都能提取到英文时替换；否则原样返回。
    """
    blocks = _extract_step_blocks(script_text)
    if not blocks or len(blocks) != len(steps):
        if blocks:
            print(f"[话术] STEP 段数({len(blocks)}) 与计划步数({len(steps)}) 不一致，保持原计划")
        return steps

    new_steps = []
    changed = 0
    for st, (eng, zh) in zip(steps, blocks):
        s = dict(st)
        old = (st.get("text") or "").strip()
        # 计划里带 ||| 分段（AI 标好的断点）而正文没标 → 保留计划里的分段版本，
        # 否则会把断点覆盖掉，变成一条超长消息
        if "|||" in old and eng and "|||" not in eng:
            new_steps.append(s)
            continue
        if eng and eng.strip() != old:
            s["text"] = eng.strip()
            changed += 1
        if zh:
            s["text_zh"] = zh
        new_steps.append(s)
    if changed:
        print(f"[话术] 计划内容已按正文 STEP 对齐（{changed} 步被更正）")
    return new_steps


# Phase 26：稳定的公共别名，供拆分后的 API 模块直接使用。
plan_time_visible = _plan_time_visible
