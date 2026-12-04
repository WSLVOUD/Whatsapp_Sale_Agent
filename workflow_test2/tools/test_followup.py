#!/usr/bin/env python
"""
跟踪反馈 Agent 本地测试（只用本地 .env 里的模型配置，不经过服务器、不写库、不发消息）

用法：

  1) 完全离线，指定客户类型直接测：
     python tools/test_followup.py --type price_dissatisfied \
            --message "the price is a bit high for us"

  2) 用真实客户的历史 + 真实画像（会读数据库，只读不写）：
     python tools/test_followup.py --chat 60164489460@c.us --recipient sam \
            --message "the price is a bit high for us"

  3) 交互式连续对话（模拟砍价拉锯，上下文自己维护）：
     python tools/test_followup.py --type bargaining --interactive

输出每次都会给三块：
  · 客户这句话
  · 模型原始输出（看有没有偷写分析）
  · 清洗后真正会发给客户的话
"""
import argparse
import asyncio
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from dotenv import load_dotenv

from openai import OpenAI

from llm_system.followup_prompt import FollowUp_personality
from llm_system.reply_guard import strip_analysis, sanitize_reply

CLIENT = OpenAI(api_key=os.getenv("OPENAI_API_KEY"), base_url=os.getenv("OPENAI_API_BASE"))
MODEL = os.getenv("FOLLOWUP_TEST_MODEL", "deepseek-v4-flash")


# ---------------- 数据准备 ----------------

def load_index():
    from agents_tools.skill_customer import load_index as _li
    return _li()


def playbook_of(type_key: str) -> str:
    from agents_tools.skill_customer import get_playbook_text
    return get_playbook_text(type_key) or ""


def build_hint_from_type(type_key: str) -> str:
    idx = load_index()
    name = (idx.get("types") or {}).get(type_key, {}).get("name") or type_key
    pb = playbook_of(type_key)
    return (f"## Customer profile (测试手动指定)\n"
            f"Type: {name} ({type_key})\n\n"
            f"## Playbook for this customer type\n{pb}\n")


def build_hint_from_db(chat_id: str):
    """读数据库里的画像 + 心法（只读）"""
    from dbmysql.caozuo import init_db_pool, close_db_pool, get_db_connection
    return chat_id


async def fetch_from_db(chat_id: str, recipient: str, limit: int):
    """返回 (history_text, hint_text, profile_dict)"""
    import aiomysql
    from agents_tools.skill_customer import build_skill_hint, get_profile

    def env(n):
        return (os.getenv(f"WORKFLOW_DB_{n}") or os.getenv(f"WHATSAPP_DB_{n}")
                or os.getenv(n))

    pool = await aiomysql.create_pool(
        host=env("HOST"), port=int(env("PORT") or 3306), db=env("NAME"),
        user=env("USER"), password=env("PASSWORD"), charset="utf8mb4",
        minsize=1, maxsize=2, autocommit=True)
    try:
        async with pool.acquire() as c:
            async with c.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT chat FROM conversations "
                    "WHERE phone_number=%s AND recipient=%s "
                    "ORDER BY time DESC LIMIT %s", (chat_id, recipient, limit))
                rows = [r["chat"] for r in await cur.fetchall()]
        rows.reverse()
        history = "\n".join(str(r) for r in rows) if rows else "（没有历史，这是第一句）"

        # build_skill_hint 用的是 6003 的全局连接池，这里临时把 pool 塞进去
        import dbmysql.caozuo as caozuo
        caozuo.db_pool = pool
        hint = await build_skill_hint(chat_id, allow_all=True)
        prof = await get_profile(chat_id) or {}
        return history, hint, prof
    finally:
        pool.close()
        await pool.wait_closed()


# ---------------- 调用模型 ----------------

def ask(history_text: str, hint_text: str, message: str) -> str:
    user_content = (
        f"chat_history:\n{history_text}\n\n"
        f"Hint:\n{hint_text}\n"
        f"New message from the customer:\n{message}\n"
    )
    resp = CLIENT.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": FollowUp_personality},
            {"role": "user", "content": user_content},
        ],
        temperature=0.4,
    )
    return (resp.choices[0].message.content or "").strip()


def show(message: str, raw: str):
    final = strip_analysis(raw)
    print("\n" + "-" * 72)
    print("👤 客户：", message)
    print("-" * 72)
    print("🧪 模型原始输出：")
    print(raw or "（空）")
    print("-" * 72)
    if final:
        print("✅ 真正会发给客户：")
        print(sanitize_reply(final))
        if raw.strip() != final.strip():
            print("\n   ⚠️ 原始输出被清洗过（说明模型写了分析/格式），见上面两块对比")
    else:
        print("⚠️ 清洗后为空 —— 这段不会发给客户（模型只写了分析，没给话术）")
    print("-" * 72)


# ---------------- 主流程 ----------------

async def run_once(args):
    if args.type:
        idx = load_index()
        if args.type not in (idx.get("types") or {}):
            print(f"❌ 没有这个类型：{args.type}")
            print("   可用：", ", ".join(sorted((idx.get("types") or {}).keys())))
            return
        hint = build_hint_from_type(args.type)
        history = args.history or "（没有历史，这是第一句）"
        name = (idx["types"][args.type] or {}).get("name")
        print(f"[本地测试] 类型={name}（{args.type}）  心法={len(hint)} 字符")
    else:
        if not args.chat:
            print("❌ 要么用 --chat 指定客户，要么用 --type 指定客户类型")
            return
        history, hint, prof = await fetch_from_db(
            args.chat, args.recipient, args.history_limit
        )
        name = prof.get("profile_type")
        print(f"[本地测试] ChatID={args.chat}  画像={name} "
              f"置信度={prof.get('confidence')}  心法={len(hint)} 字符  历史={len(history.splitlines())} 行")
        if not hint:
            print("   ⚠️ 这个客户还没有画像，心法为空 —— 建议先用 --type 指定类型测")

    raw = ask(history, hint, args.message)
    show(args.message, raw)


async def run_interactive(args):
    if args.type:
        hint = build_hint_from_type(args.type)
        name = (load_index()["types"][args.type] or {}).get("name")
    else:
        history_db, hint, prof = await fetch_from_db(
            args.chat, args.recipient, args.history_limit
        )
        name = prof.get("profile_type")
    print(f"[交互模式] 画像={name}  输入 exit 退出，输入 /reset 清空上下文")
    print("   （每句都会显示 原始输出 与 清洗后 两版）")

    turns = []
    while True:
        try:
            msg = input("\n👤 客户> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not msg:
            continue
        if msg.lower() in ("exit", "quit", "q"):
            break
        if msg == "/reset":
            turns = []
            print("（上下文已清空）")
            continue

        history = "\n".join(
            ("user: " + t["msg"]) if t["who"] == "user" else ("ai: " + t["reply"])
            for t in turns
        )
        raw = ask(history, hint, msg)
        show(msg, raw)
        final = sanitize_reply(strip_analysis(raw)) if strip_analysis(raw) else ""
        turns.append({"who": "user", "msg": msg})
        if final:
            turns.append({"who": "ai", "reply": final})


def main():
    ap = argparse.ArgumentParser(description="跟踪反馈 Agent 本地测试")
    ap.add_argument("--chat", help="客户 ChatID，例如 60164489460@c.us（会读该客户的真实历史和画像）")
    ap.add_argument("--recipient", help="业务账号（使用 --chat 读取真实历史时必填）")
    ap.add_argument("--type", help="强制指定客户类型 key，例如 price_dissatisfied")
    ap.add_argument("--message", "-m", default="", help="客户说的一句话")
    ap.add_argument("--history", default="", help="直接给一段历史文本（配合 --type 用）")
    ap.add_argument("--history-limit", type=int, default=20, help="从数据库取多少条历史")
    ap.add_argument("--interactive", "-i", action="store_true", help="交互式连续对话")
    ap.add_argument("--list-types", action="store_true", help="列出全部 20 类客户")
    args = ap.parse_args()

    if args.list_types:
        idx = load_index()
        items = sorted(((k, (v or {}).get("name"), (v or {}).get("order") or 99)
                        for k, v in (idx.get("types") or {}).items()),
                       key=lambda x: x[2])
        print("可用客户类型：")
        for k, n, o in items:
            print(f"  {o:>2}. {k:24} {n}")
        return

    if args.chat and not args.type and not args.recipient:
        ap.error("使用 --chat 读取数据库历史时必须指定 --recipient")

    if args.interactive:
        asyncio.run(run_interactive(args))
    else:
        if not args.message:
            ap.error("非交互模式必须给 --message")
        asyncio.run(run_once(args))


if __name__ == "__main__":
    main()
