"""
把 docs/warmth0.txt 按 20 个客户类型切成独立的心法文件。

用法：
    cd C:\\Sale_agent\\workflow_test2
    C:\\Sale_agent\\venv\\Scripts\\python.exe tools\\split_skills.py

输出：
    docs/skills/customer_analysis/playbook/01_xxx.md ... 20_xxx.md
    docs/skills/customer_analysis/index.json     （类型↔文件 + 源文件 md5）
"""
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "docs", "warmth0.txt")
SKILL_DIR = os.path.join(ROOT, "docs", "skills", "customer_analysis")
PLAYBOOK_DIR = os.path.join(SKILL_DIR, "playbook")

# 类型中文名 → 英文 key（给代码用）
TYPE_KEY = {
    "正在商量的客户": "negotiating",
    "毫无回应的客户": "silent",
    "对价格不满的客户": "price_dissatisfied",
    "正在考虑的客户": "considering",
    "要对比多个商家的客户": "comparing_multiple",
    "多方比价的客户": "comparing",
    "高端客户": "high_end",
    "熟人客户": "acquaintance",
    "急于问价格的客户": "urgent_price",
    "一直砍价的客户": "bargaining",
    "预算不足的客户": "budget_short",
    "建立不起信任的客户": "no_trust",
    "成交后拖款的客户": "late_payment",
    "抢单秘诀": "grab_order",
    "被坑过不敢买的客户": "burned_before",
    "破冰秘诀": "ice_break",
    "逼单秘诀": "close_push",
    "被介绍去别家的客户": "referred_elsewhere",
    "品类拓展": "upsell",
    "裂变转介绍": "referral",
}

# 第一批启用的类型（成交前最有用的 6 类）
PRE_DEAL_ENABLED = ["comparing", "comparing_multiple", "budget_short",
                    "price_dissatisfied", "silent", "urgent_price"]


MAX_CHARS = 4000


def strip_examples(text: str) -> str:
    """
    保留整节（心法就在示例里，删了就没内容了），只做长度上限控制。
    超过 MAX_CHARS 就截断，并在末尾标注。
    """
    t = text.strip()
    if len(t) <= MAX_CHARS:
        return t
    return t[:MAX_CHARS].rstrip() + "\n\n...（本节内容较长，已截断）"


def main():
    if not os.path.exists(SRC):
        print(f"SOURCE NOT FOUND: {SRC}")
        return 1

    src = open(SRC, encoding="utf-8").read()
    src_md5 = hashlib.md5(src.encode("utf-8")).hexdigest()

    marks = [(m.start(), m.group(0)) for m in re.finditer(r"#\s*<([^>]+)>", src)]
    if not marks:
        print("NO SECTIONS FOUND")
        return 1

    os.makedirs(PLAYBOOK_DIR, exist_ok=True)
    for f in os.listdir(PLAYBOOK_DIR):
        if f.endswith(".md"):
            os.remove(os.path.join(PLAYBOOK_DIR, f))

    index = {}
    total_in = 0
    total_out = 0
    print(f"source: {len(src)} chars, md5={src_md5}")
    print(f"sections: {len(marks)}\n")

    for i, (pos, mark) in enumerate(marks, 1):
        end = marks[i][0] if i < len(marks) else len(src)
        body = src[pos:end].strip()
        name = re.match(r"#\s*<([^>]+)>", body).group(1).strip()
        key = TYPE_KEY.get(name, f"type_{i:02d}")
        clean = strip_examples(body)

        fname = f"{i:02d}_{key}.md"
        fpath = os.path.join(PLAYBOOK_DIR, fname)
        open(fpath, "w", encoding="utf-8").write(clean)

        index[key] = {
            "file": fname,
            "name": name,
            "order": i,
            "chars": len(clean),
            "enabled_pre_deal": key in PRE_DEAL_ENABLED,
        }
        total_in += len(body)
        total_out += len(clean)
        print(f"  {i:2d}. {name:22s} {len(body):5d} -> {len(clean):5d} chars  ({key})")

    meta = {
        "source": "docs/warmth0.txt",
        "source_md5": src_md5,
        "sections": len(marks),
        "total_chars_raw": total_in,
        "total_chars_stripped": total_out,
        "generated_by": "tools/split_skills.py",
        "enabled_pre_deal": PRE_DEAL_ENABLED,
    }
    open(os.path.join(SKILL_DIR, "index.json"), "w", encoding="utf-8").write(
        json.dumps({"meta": meta, "types": index}, ensure_ascii=False, indent=2))

    print(f"\nOK {len(marks)} sections, {total_in} -> {total_out} chars")
    print(f"OUT: {PLAYBOOK_DIR}")
    print(f"INDEX: {os.path.join(SKILL_DIR, 'index.json')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
