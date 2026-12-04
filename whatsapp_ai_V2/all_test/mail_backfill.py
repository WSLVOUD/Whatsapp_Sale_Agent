"""
邮箱历史补抓脚本（多文件夹）

为什么需要：
    原来的 receive_email.py 只读 INBOX、sent_email.py 只读 Sent Messages，
    而且每天只同步"当天"。销售把邮件归档到自定义文件夹后，CRM 里就再也看不到，
    「对接历史 → 邮件联系」经常是空的。

这个脚本做的事：
    1) 遍历每个账号的**所有**文件夹（跳过垃圾箱 / 草稿 / 已删除）
    2) 按 (账号, 文件夹, uid) 去重，已有的不重复插入
    3) 收件类文件夹 → received_mails；发送类文件夹 → sent_mails + mail_recipients
    4) 原始 .eml 落盘，file_path 里带上文件夹名，方便 email_content 接口读取

用法：
    # 第一次先建表结构（加 folder 列 + 调整唯一索引，幂等）
    python mail_backfill.py --migrate

    # 先看会抓多少（不动数据库）
    python mail_backfill.py --all --since 01-Jun-2026 --dry-run

    # 真正写入（全部账号、6 月 1 日以后）
    python mail_backfill.py --all --since 01-Jun-2026

    # 只补一个人
    python mail_backfill.py --account ethan.dai@isemc.com --since 01-Jan-2026

    # 指定文件夹
    python mail_backfill.py --account ethan.dai@isemc.com --folders INBOX "客户/Asyst"
"""

import argparse
import asyncio
import imaplib
import os
import re
import sys
from datetime import datetime
from email import policy
from email.header import decode_header
from email.parser import BytesParser
from email.utils import getaddresses, parsedate_to_datetime

import aiomysql

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common_func.client_data import init_db_pool, close_db_pool, get_db_connection

# 账号配置直接复用收件脚本里的（避免密码写两份）。
# 优先 import；如果本机缺 pytz 之类的依赖，就直接从源码里把 EMAIL_ACCOUNTS 字面量抠出来。
def _load_accounts():
    try:
        from all_test.received_email import EMAIL_ACCOUNTS as _A  # type: ignore
        return _A
    except Exception:
        pass
    try:
        from received_email import EMAIL_ACCOUNTS as _A  # type: ignore
        return _A
    except Exception:
        pass

    import ast as _ast
    here = os.path.dirname(os.path.abspath(__file__))
    src_path = os.path.join(here, "received_email.py")
    src = open(src_path, encoding="utf-8").read()
    tree = _ast.parse(src)
    for node in tree.body:
        if isinstance(node, _ast.Assign):
            for t in node.targets:
                if isinstance(t, _ast.Name) and t.id == "EMAIL_ACCOUNTS":
                    return _ast.literal_eval(node.value)
    raise RuntimeError("在 received_email.py 里找不到 EMAIL_ACCOUNTS")


EMAIL_ACCOUNTS = _load_accounts()

IMAP_SERVER = "imap.exmail.qq.com"

RECEIVED_BASE = "/data/received_mails"
SENT_BASE = "/data/mails"

# 这些文件夹不抓
SKIP_FOLDER_PATTERNS = ("junk", "spam", "trash", "deleted", "draft", "草稿", "垃圾", "已删除")

# 名字里带这些词 → 当成"发件箱"
SENT_FOLDER_PATTERNS = ("sent", "已发送", "发件箱")

_YEAR_RE = re.compile(r"(20\d{2})")


# ============ 小工具 ============

def _decode(value) -> str:
    if not value:
        return ""
    try:
        parts = decode_header(value)
    except Exception:
        return str(value)
    out = []
    for text, charset in parts:
        if isinstance(text, bytes):
            try:
                out.append(text.decode(charset or "utf-8", "replace"))
            except Exception:
                out.append(text.decode("utf-8", "replace"))
        else:
            out.append(str(text))
    return "".join(out).strip()


def _parse_date(value):
    if not value:
        return None
    try:
        dt = parsedate_to_datetime(value)
        if dt is None:
            return None
        if dt.tzinfo is not None:
            dt = dt.astimezone().replace(tzinfo=None)
        return dt
    except Exception:
        return None


def _sender_email(msg) -> str:
    addrs = getaddresses([_decode(msg.get("From", ""))])
    for _, addr in addrs:
        if addr and "@" in addr:
            return addr.strip().lower()
    return ""


def _recipients(msg) -> str:
    """To + Cc 合并成一个字符串，保留 "Name <a@b.com>" 形式"""
    raw = _decode(msg.get("To", ""))
    cc = _decode(msg.get("Cc", ""))
    parts = [p for p in (raw, cc) if p]
    return ", ".join(parts)[:500]


def _recipient_addresses(msg):
    addrs = getaddresses([_decode(msg.get("To", "")), _decode(msg.get("Cc", ""))])
    out = []
    for _, addr in addrs:
        a = (addr or "").strip().lower()
        if a and "@" in a and a not in out:
            out.append(a)
    return out


def _folder_slug(name: str) -> str:
    """文件夹名 → 可用作目录名（保留可读性）"""
    slug = name.replace("&", "_").replace("/", "_").replace("\\", "_")
    slug = re.sub(r"\s+", "_", slug).strip("_")
    return slug or "folder"


def _is_sent_folder(name: str) -> bool:
    low = name.lower()
    return any(p in low for p in SENT_FOLDER_PATTERNS)


def _should_skip(name: str) -> bool:
    low = name.lower()
    return any(p in low for p in SKIP_FOLDER_PATTERNS)


def _eml_path(base: str, account: str, folder: str, uid: int, send_date) -> str:
    local = account.split("@")[0]
    year = str(send_date.year) if send_date else str(datetime.now().year)
    return os.path.join(base, local, year, _folder_slug(folder), f"{uid}.eml")


# ============ 数据库结构 ============

MIGRATIONS = [
    # received_mails：加 folder，老数据都是 INBOX
    ("received_mails_add_folder",
     "ALTER TABLE received_mails ADD COLUMN folder VARCHAR(100) NOT NULL DEFAULT ''"),
    ("received_mails_fill_folder",
     "UPDATE received_mails SET folder='INBOX' WHERE folder='' OR folder IS NULL"),
    ("received_mails_drop_old_uk",
     "ALTER TABLE received_mails DROP INDEX uk_account_uid"),
    ("received_mails_add_new_uk",
     "ALTER TABLE received_mails ADD UNIQUE KEY uk_account_folder_uid (account_email, folder, uid)"),

    # sent_mails：同理
    ("sent_mails_add_folder",
     "ALTER TABLE sent_mails ADD COLUMN folder VARCHAR(100) NOT NULL DEFAULT ''"),
    ("sent_mails_fill_folder",
     "UPDATE sent_mails SET folder='Sent Messages' WHERE folder='' OR folder IS NULL"),
    ("sent_mails_drop_old_uk",
     "ALTER TABLE sent_mails DROP INDEX uk_sender_uid"),
    ("sent_mails_add_new_uk",
     "ALTER TABLE sent_mails ADD UNIQUE KEY uk_sender_folder_uid (sender, folder, uid)"),
]


async def run_migrations():
    async with get_db_connection() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute("SET SESSION lock_wait_timeout = 60")
            for name, sql in MIGRATIONS:
                try:
                    await cur.execute(sql)
                    await conn.commit()
                    print(f"  ✅ {name}")
                except Exception as e:
                    msg = str(e)
                    # 列已存在 / 索引不存在 这类都算"已完成"
                    if any(k in msg for k in ("Duplicate column", "check that column/key exists", "Duplicate key name")):
                        print(f"  -  {name}（已存在，跳过）")
                    else:
                        print(f"  ❌ {name}: {msg[:120]}")


# ============ 抓取 ============

async def _existing_uids(cur, account: str, folder: str, table: str, owner_col: str) -> set:
    await cur.execute(
        f"SELECT uid FROM {table} WHERE {owner_col}=%s AND folder=%s", (account, folder))
    return {int(r["uid"]) for r in await cur.fetchall()}


def _list_folders(mail) -> list:
    typ, boxes = mail.list()
    if typ != "OK":
        return []
    names = []
    for raw in boxes:
        line = raw.decode("utf-8", "replace")
        # (\HasNoChildren) "/" "INBOX"
        m = re.match(r'\((?P<flags>[^)]*)\)\s+"(?P<sep>[^"]*)"\s+(?P<name>.+)$', line)
        if not m:
            continue
        flags = m.group("flags")
        name = m.group("name").strip()
        if name.startswith('"') and name.endswith('"'):
            name = name[1:-1]
        if "\\Noselect" in flags.replace("\\NoSelect", "\\Noselect"):
            continue
        names.append(name)
    return names


def fetch_folder(account_cfg, folder: str, since: str | None, limit: int | None):
    """返回 (mails, is_sent)"""
    username = account_cfg["username"]
    password = account_cfg["password"]

    mail = imaplib.IMAP4_SSL(IMAP_SERVER, timeout=60)
    mail.login(username, password)
    try:
        typ, data = mail.select(f'"{folder}"', readonly=True)
        if typ != "OK":
            print(f"     ! 无法打开 {folder}")
            return [], _is_sent_folder(folder)

        criteria = f'SINCE "{since}"' if since else "ALL"
        typ, res = mail.uid("SEARCH", None, criteria)
        if typ != "OK":
            print(f"     ! 搜索失败 {folder}")
            return [], _is_sent_folder(folder)

        uids = [int(u) for u in (res[0].split() if res and res[0] else [])]
        if limit:
            uids = uids[-limit:]
        print(f"     {folder}: 命中 {len(uids)} 封")

        out = []
        for idx, uid in enumerate(uids, 1):
            try:
                typ, msg_data = mail.uid("FETCH", str(uid), "(RFC822)")
                if typ != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                    continue
                raw = msg_data[0][1]
                msg = BytesParser(policy=policy.default).parsebytes(raw)

                send_date = _parse_date(msg.get("Date"))
                if not send_date:
                    continue

                subject = _decode(msg.get("Subject", ""))[:500]
                sender = _sender_email(msg)
                if not sender:
                    continue

                out.append({
                    "uid": uid,
                    "subject": subject,
                    "sender": sender,
                    "send_date": send_date,
                    "recipient_list": _recipients(msg),
                    "recipients": _recipient_addresses(msg),
                    "raw": raw,
                    "folder": folder,
                })
                if idx % 50 == 0:
                    print(f"       ...已读 {idx}/{len(uids)}")
            except Exception as e:
                print(f"       ! uid={uid} 失败: {type(e).__name__} {str(e)[:60]}")
        return out, _is_sent_folder(folder)
    finally:
        try:
            mail.logout()
        except Exception:
            pass


async def save_received(cur, account: str, mails, dry_run: bool) -> int:
    inserted = 0
    for m in mails:
        path = _eml_path(RECEIVED_BASE, account, m["folder"], m["uid"], m["send_date"])
        if not dry_run:
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                if not os.path.exists(path):
                    with open(path, "wb") as f:
                        f.write(m["raw"])
            except Exception as e:
                print(f"       ! 写文件失败 {path}: {e}")
                continue
            await cur.execute(
                "INSERT IGNORE INTO received_mails "
                "(uid, subject, sender, send_date, recipient_list, file_path, account_email, folder) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (m["uid"], m["subject"], m["sender"], m["send_date"],
                 m["recipient_list"], path, account, m["folder"]))
            if cur.rowcount > 0:
                inserted += 1
        else:
            inserted += 1
    return inserted


async def save_sent(cur, account: str, mails, dry_run: bool) -> int:
    inserted = 0
    for m in mails:
        path = _eml_path(SENT_BASE, account, m["folder"], m["uid"], m["send_date"])
        if dry_run:
            inserted += 1
            continue
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if not os.path.exists(path):
                with open(path, "wb") as f:
                    f.write(m["raw"])
        except Exception as e:
            print(f"       ! 写文件失败 {path}: {e}")
            continue

        await cur.execute(
            "INSERT IGNORE INTO sent_mails "
            "(uid, subject, sender, send_date, recipient_list, file_path, folder) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (m["uid"], m["subject"], m["sender"], m["send_date"],
             m["recipient_list"], path, m["folder"]))
        if cur.rowcount <= 0:
            continue
        inserted += 1
        await cur.execute("SELECT LAST_INSERT_ID() AS id")
        mail_id = (await cur.fetchone())["id"]
        for addr in m["recipients"]:
            await cur.execute(
                "INSERT IGNORE INTO mail_recipients (mail_id, recipient_email) VALUES (%s,%s)",
                (mail_id, addr))
    return inserted


async def backfill(accounts, since, folders_filter, limit, dry_run):
    total = 0
    for cfg in accounts:
        account = cfg["username"]
        print(f"\n=== {account} ===")
        mail = imaplib.IMAP4_SSL(IMAP_SERVER, timeout=60)
        mail.login(account, cfg["password"])
        try:
            folders = _list_folders(mail)
        finally:
            try:
                mail.logout()
            except Exception:
                pass

        if folders_filter:
            folders = [f for f in folders if f in folders_filter]
        picked = [f for f in folders if not _should_skip(f)]
        print(f"  文件夹 {len(folders)} 个，本次处理 {len(picked)} 个: {picked}")

        async with get_db_connection() as conn:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute("SET SESSION lock_wait_timeout = 30")
                for folder in picked:
                    try:
                        mails, is_sent = fetch_folder(cfg, folder, since, limit)
                        if not mails:
                            continue

                        table = "sent_mails" if is_sent else "received_mails"
                        owner = "sender" if is_sent else "account_email"
                        existing = await _existing_uids(cur, account, folder, table, owner)
                        new_mails = [m for m in mails if m["uid"] not in existing]
                        print(f"     → 新增 {len(new_mails)} 封（已有 {len(existing)}）")

                        if is_sent:
                            n = await save_sent(cur, account, new_mails, dry_run)
                        else:
                            n = await save_received(cur, account, new_mails, dry_run)

                        if not dry_run:
                            await conn.commit()
                        total += n
                        print(f"     ✅ 写入 {n} 封")
                    except Exception as e:
                        print(f"     ❌ {folder} 失败: {type(e).__name__} {str(e)[:100]}")
    return total


def main():
    ap = argparse.ArgumentParser(description="邮箱历史补抓（所有文件夹）")
    ap.add_argument("--migrate", action="store_true", help="只做表结构迁移")
    ap.add_argument("--account", help="只处理这个邮箱")
    ap.add_argument("--all", action="store_true", help="处理所有账号")
    ap.add_argument("--since", help='起始日期，例如 01-Jun-2026（默认全部）')
    ap.add_argument("--folders", nargs="*", help="只处理这些文件夹")
    ap.add_argument("--limit", type=int, help="每个文件夹最多处理多少封（从最新开始）")
    ap.add_argument("--dry-run", action="store_true", help="只统计，不写库")
    args = ap.parse_args()

    if not (args.migrate or args.all or args.account):
        ap.print_help()
        return

    async def runner():
        await init_db_pool()
        try:
            if args.migrate:
                print("=== 表结构迁移 ===")
                await run_migrations()
                return

            accounts = EMAIL_ACCOUNTS
            if args.account:
                accounts = [a for a in EMAIL_ACCOUNTS if a["username"].lower() == args.account.lower()]
                if not accounts:
                    print("找不到账号:", args.account)
                    return

            print(f"账号 {len(accounts)} 个 | since={args.since or '全部'} | dry_run={args.dry_run}")
            n = await backfill(accounts, args.since, args.folders, args.limit, args.dry_run)
            print(f"\n共处理 {n} 封" + ("（dry-run，未写库）" if args.dry_run else "（已写库）"))
        finally:
            await close_db_pool()

    asyncio.run(runner())


if __name__ == "__main__":
    main()
