"""按手机号清理一个客户的全部聊天/客户数据（默认只统计，不删）。

为什么要有这个脚本：
    这个系统里同一个客户的数据散在十几张表（conversations / chat_history_archive /
    inbox_messages / customers / customer_contacts / new_client / client_infos /
    sales / first_contact / email_manage ...），手工 DELETE 很容易漏表，漏一张就
    会在前端"删了又回来"。所以这里用 information_schema 自动发现所有带
    phone_number / chat_id / userID / phone / conversation_id 的表。

用法（服务器上，whatsapp_ai_V2 目录、venv 已激活、.env 在同级目录）：

    python tools/clean_customer.py 8618040853527                       # 只统计，列出每张表命中多少行
    python tools/clean_customer.py 8618040853527 --apply --yes         # 真删，删之前自动把命中行导出成 JSONL
    python tools/clean_customer.py 8618040853527 --as-new-customer --yes
                                                                        # 真删 + 写 reconcile_skip，
                                                                        # 让这个号彻底变成「新客户」

安全设计：
    * 默认 dry-run；真要执行必须带 --apply / --as-new-customer 和 --yes；
    * 删除前把每张表命中的原始行写进 tools/_backup/clean_<phone>_<时间>.jsonl，
      出问题可以照着回灌；
    * 所有表在同一个事务里删，任何一张失败就整体回滚；
    * app_schema_migrations 这类元数据表会自动跳过。

为什么 --as-new-customer 要写 reconcile_skip：
    对账任务（common_func/msg_reconcile.py）会定期从 UltraMsg 拉「本地缺的消息」，
    如果只删库不写这条标记，清掉的聊天记录会被对账原样补回来 —— 等于白清。
    reconcile_skip 的语义是「created_at 之前的历史不再回补」，所以写 NOW()：
    老历史不再回来，之后客户的新消息照常对账。

注意：
    * Redis 的 offline_queue 是按业务员排队的，无法按客户删；ack 后会自行消失；
    * 客户之后如果继续发消息，webhook 会把新消息写回库——这才是正常的"新客户"。
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as _dt
import json
import os
import pathlib
import sys

import aiomysql

try:  # 服务器上有 python-dotenv；本地没有也能跑 --help
    from dotenv import load_dotenv
except ModuleNotFoundError:  # pragma: no cover
    def load_dotenv(*_args, **_kwargs):
        return False

# 允许直接 `python tools/clean_customer.py` 运行
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

PHONE_COLUMNS = ("phone_number", "chat_id", "userID", "ChatID", "phone")
CONVERSATION_COLUMNS = ("conversation_id",)
SKIP_TABLES = {
    "app_schema_migrations",
    # 不能删：这是"别把老历史对账拉回来"的标记表，
    # 重跑脚本时只更新 created_at（INSERT ... ON DUPLICATE KEY UPDATE）。
    "reconcile_skip",
}


def normalize_phone(raw: str) -> list[str]:
    """把用户输入变成库里真实存在的几种写法。"""
    value = (raw or "").strip()
    if not value:
        raise SystemExit("手机号不能为空")
    variants = {value}
    if "@" not in value:
        variants.add(f"{value}@c.us")
    return sorted(variants)


def jsonable(row: dict) -> dict:
    out = {}
    for key, val in row.items():
        if isinstance(val, (_dt.datetime, _dt.date)):
            out[key] = val.isoformat(sep=" ")
        elif isinstance(val, bytes):
            out[key] = val.decode("utf-8", "replace")
        elif isinstance(val, (int, float, str, bool)) or val is None:
            out[key] = val
        else:
            out[key] = str(val)
    return out


async def discover(conn, columns: tuple[str, ...]) -> list[tuple[str, str]]:
    sql = (
        "SELECT TABLE_NAME, COLUMN_NAME FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA = DATABASE() AND COLUMN_NAME IN (%s)"
        % ",".join(["%s"] * len(columns))
    )
    async with conn.cursor() as cur:
        await cur.execute(sql, columns)
        rows = await cur.fetchall()
    return [(t, c) for (t, c) in rows if t not in SKIP_TABLES]


def build_where(column: str, phones: list[str]) -> tuple[str, list[str]]:
    """phone 系列列用等值匹配；conversation_id 用 `<phone>+<业务员>` 前缀匹配。"""
    if column in CONVERSATION_COLUMNS:
        clauses = " OR ".join(["`%s` LIKE %%s" % column] * len(phones))
        return f"({clauses})", [f"{p}+%" for p in phones]
    placeholders = ",".join(["%s"] * len(phones))
    return f"`{column}` IN ({placeholders})", phones


async def connect():
    load_dotenv()
    return await aiomysql.connect(
        host=os.environ["WHATSAPP_DB_HOST"],
        port=int(os.environ["WHATSAPP_DB_PORT"]),
        db=os.environ["WHATSAPP_DB_NAME"],
        user=os.environ["WHATSAPP_DB_USER"],
        password=os.environ["WHATSAPP_DB_PASSWORD"],
        charset="utf8mb4",
        autocommit=False,
    )


async def ensure_skip_table(conn) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            "CREATE TABLE IF NOT EXISTS reconcile_skip ("
            "  phone_number VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NOT NULL,"
            "  reason VARCHAR(120) NULL,"
            "  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,"
            "  PRIMARY KEY (phone_number)"
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci")


# 对账的判定是 `消息时间 <= created_at 就跳过`，所以把 created_at 写成"未来"
# 等价于「这个号码永远不参与回填」——连以后漏收的消息也不补。
FOREVER = "2099-12-31 23:59:59"


async def mark_no_backfill(phone_arg: str, require_yes: bool) -> int:
    """只写「永久禁止回填」标记，不删任何数据。"""
    if not require_yes:
        print("为了防手滑：--no-backfill 必须同时带 --yes")
        return 2
    phones = normalize_phone(phone_arg)
    conn = await connect()
    try:
        await ensure_skip_table(conn)
        async with conn.cursor() as cur:
            for phone in phones:
                await cur.execute(
                    "INSERT INTO reconcile_skip (phone_number, reason, created_at) "
                    "VALUES (%s, %s, %s) "
                    "ON DUPLICATE KEY UPDATE created_at = VALUES(created_at), "
                    "reason = VALUES(reason)",
                    (phone, "no-backfill:永久跳过", FOREVER))
        await conn.commit()
        print(f"已标记：{', '.join(phones)} 不再参与消息回填（created_at={FOREVER}）")
        print("注意：这条标记会让该号码「连以后 webhook 漏收的消息也不补」；")
        print("      想恢复，把它改回 NOW() 即可。")
    finally:
        conn.close()
    return 0


async def main() -> int:
    parser = argparse.ArgumentParser(description="按手机号清理客户数据")
    parser.add_argument("phone", help="例如 8618040853527 或 8618040853527@c.us")
    parser.add_argument("--apply", action="store_true", help="真正执行删除")
    parser.add_argument("--yes", action="store_true", help="与 --apply 一起用，确认已知风险")
    parser.add_argument(
        "--as-new-customer",
        action="store_true",
        help="清理后让这个号码彻底变成新客户：写 reconcile_skip，防止对账把 UltraMsg 上的老历史拉回来",
    )
    parser.add_argument(
        "--no-backfill",
        action="store_true",
        help="只写「永久禁止回填」标记（不删数据）：该号码连以后漏收的消息也不补",
    )
    args = parser.parse_args()

    if args.no_backfill:
        return await mark_no_backfill(args.phone, require_yes=args.yes)

    if args.as_new_customer:
        # 「伪装成新客户」必然要写库，所以自动进入 apply 模式，但仍要 --yes
        args.apply = True

    if args.apply and not args.yes:
        print("为了防手滑：--apply / --as-new-customer 必须同时带 --yes")
        return 2

    phones = normalize_phone(args.phone)

    conn = await connect()

    targets = await discover(conn, PHONE_COLUMNS + CONVERSATION_COLUMNS)
    if not targets:
        print("没有找到任何匹配的表，检查连接的是不是正确的库")
        return 1

    await ensure_skip_table(conn)


    backup_dir = pathlib.Path(__file__).resolve().parent / "_backup"
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = backup_dir / f"clean_{phones[0].split('@')[0]}_{stamp}.jsonl"

    print(f"目标号码: {', '.join(phones)}")
    print(f"模式    : {'APPLY（会删）' if args.apply else 'DRY-RUN（只看不删）'}"
          f"{' + 伪装成新客户' if args.as_new_customer else ''}")
    print("-" * 72)

    total_hits = 0
    total_deleted = 0
    backup_fh = None
    if args.apply:
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_fh = backup_path.open("w", encoding="utf-8")

    try:
        for table, column in targets:
            where, params = build_where(column, phones)
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(f"SELECT COUNT(*) AS n FROM `{table}` WHERE {where}", params)
                row = await cur.fetchone()
                count = int((row or {}).get("n") or 0)
                if not count:
                    continue
                total_hits += count
                print(f"{table:<28} {column:<16} {count:>6} 行")
                if not args.apply:
                    continue

                # 先备份这批发要删的行
                await cur.execute(f"SELECT * FROM `{table}` WHERE {where}", params)
                for item in await cur.fetchall():
                    backup_fh.write(json.dumps(
                        {"table": table, "row": jsonable(item)},
                        ensure_ascii=False) + "\n")

                await cur.execute(f"DELETE FROM `{table}` WHERE {where}", params)
                total_deleted += cur.rowcount
                print(f"    -> 已删除 {cur.rowcount} 行")

        print("-" * 72)
        if args.apply:
            if total_deleted != total_hits:
                await conn.rollback()
                print(f"行数不一致（命中 {total_hits} / 删除 {total_deleted}），已回滚，未改动任何数据")
                return 3

            if args.as_new_customer:
                # 关键一步：对账任务会从 UltraMsg 拉回「本地缺的消息」。
                # 不写这条，清掉的聊天记录会被对账重新补回来（假清理）。
                # reconcile_skip 的语义是「created_at 之前的历史不再回补」，
                # 之后的新消息照常对账，所以这里写 NOW()。
                async with conn.cursor() as cur:
                    for phone in phones:
                        await cur.execute(
                            "INSERT INTO reconcile_skip (phone_number, reason, created_at) "
                            "VALUES (%s, %s, NOW()) "
                            "ON DUPLICATE KEY UPDATE created_at = VALUES(created_at), "
                            "reason = VALUES(reason)",
                            (phone, "cleanup:as-new-customer"))
                print("已写 reconcile_skip：UltraMsg 上的老历史不会被对账拉回来")

            await conn.commit()
            print(f"完成：共删除 {total_deleted} 行")
            print(f"备份：{backup_path}")
            if args.as_new_customer:
                print("这个号码现在等同于新客户：")
                print("  * 客户档案 / AI 开关 / 归属 / 建联记录 / 邮件分配 全部清空")
                print("  * 下一条消息进来会走 /client/card 的建号逻辑（ai_state=1，card=new gay）")
            else:
                print("提示：如只想删聊天记录、保留客户档案，用 --as-new-customer 的反面（默认就是全清）")
            print("提示：Redis 的 offline_queue 是按业务员排的，不能按客户删；ack 后会自行消失")
        else:
            if args.as_new_customer:
                print("另外会写 reconcile_skip（防止对账把老历史拉回来）")
            print(f"命中 {total_hits} 行。确认无误后加 --apply --yes 再跑一次。")
    finally:
        if backup_fh:
            backup_fh.close()
        conn.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
