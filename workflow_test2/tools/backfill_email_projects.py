"""批量回填邮箱客户的「项目信息」：IMAP 取邮件 → 模型总结 → 写库

用法：
    python -m tools.backfill_email_projects            # 全部补
    python -m tools.backfill_email_projects --limit 20 # 只补 20 个
"""

import argparse
import asyncio
import imaplib
import json
import os
import sys
import time

sys.path.insert(0, r"C:\Sale_agent\workflow_test2")
from dotenv import load_dotenv


import aiomysql

from dbmysql.caozuo import get_db_connection
from api.email_system import _parse_full_email
from api.email_project import summarize_email_to_customer

USERS_FILE = os.path.join(r"C:\Sale_agent\workflow_test2", "users.json")
IMAP_HOST = "imap.exmail.qq.com"

_SKIP = (
    "isemc.com", "mingdao", "mingdaoyun", "noreply", "no-reply", "postmaster",
    "mailer-daemon", "weixin.qq.com", "semrush", "aioseo", "icopify",
    "amassfreight", "kaiyuancn", "penavico", "ecuworldwide", "brevosend",
    "australiadirectfreight", "goldluckled", "kindomled", "alibaba", "made-in-china",
)


def env(n):
    return os.getenv(f"WORKFLOW_DB_{n}") or os.getenv(f"WHATSAPP_DB_{n}") or os.getenv(n)


def _html_to_text(html: str) -> str:
    """把 HTML 正文粗暴转成纯文本（很多询盘邮件只有 HTML 正文）"""
    import html as _html
    import re
    if not html:
        return ""
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html)
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"(?i)</p>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = _html.unescape(s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def load_creds() -> dict:
    data = json.load(open(USERS_FILE, encoding="utf-8"))
    out = {}
    for u in data:
        name = u.get("name")
        if name and u.get("email_user") and u.get("email_auth_code"):
            out[name] = (u["email_user"], u["email_auth_code"])
    return out


async def pending(limit=None):
    conn = await aiomysql.connect(
        host=env("HOST"), port=int(env("PORT") or 3306), db=env("NAME"),
        user=env("USER"), password=env("PASSWORD"), charset="utf8mb4")
    try:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                """SELECT c.phone_number, c.email, c.recipient
                   FROM customers c
                   LEFT JOIN client_infos ci ON ci.phone_number = c.phone_number
                   WHERE c.phone_number LIKE 'email-%'
                     AND c.email IS NOT NULL AND c.email <> ''
                     AND (ci.project_info IS NULL
                          OR ci.project_info IN ('', 'null', '{}'))
                   ORDER BY c.id DESC""")
            rows = await cur.fetchall()
            rows = [r for r in rows
                    if not any(b in (r["email"] or "").lower() for b in _SKIP)]
            return rows[:limit] if limit else rows
    finally:
        conn.close()


class Inbox:
    """每个业务员复用一条 IMAP 连接

    注意：腾讯企业邮（exmail）对 SEARCH FROM 支持有问题——不管传什么地址都返回整个收件箱，
    所以这里改成「先把所有邮件的 From 头拉一遍建索引」，再按地址找对应 uid。
    """

    def __init__(self, creds):
        self.creds = creds
        self.conns = {}
        self.index = {}     # name -> {email_lower: [uid, ...]}
        self.all_ids = {}   # name -> [所有 uid]
        self.pos = {}       # name -> 已经从最新往前扫了多少封
        self.cursor_cache = {}

    def conn(self, name):
        if name not in self.creds:
            return None, None
        c = self.conns.get(name)
        if c is None:
            user, code = self.creds[name]
            m = imaplib.IMAP4_SSL(IMAP_HOST, 993)
            m.login(user, code)
            m.select("INBOX")
            self.conns[name] = m
            c = m
        return c, self.creds[name][0]

    def _ids(self, name):
        if name in self.all_ids:
            return self.all_ids[name]
        m, _ = self.conn(name)
        ids = []
        if m:
            try:
                typ, data = m.search(None, "ALL")
                ids = data[0].split() if data and data[0] else []
            except Exception as e:
                print(f"    取邮件列表失败 {name}: {str(e)[:50]}")
        self.all_ids[name] = ids
        return ids

    def _scan_chunk(self, name, size=300):
        """从最新往前扫一批 From 头，累积到索引里（腾讯企业邮的 SEARCH 不可用，只能自己扫）"""
        m, _ = self.conn(name)
        ids = self._ids(name)
        if not m or not ids:
            return
        pos = self.pos.get(name, 0)
        if pos >= len(ids):
            return
        start = max(0, len(ids) - pos - size)
        end = len(ids) - pos
        chunk_ids = ids[start:end]
        if not chunk_ids:
            self.pos[name] = len(ids)
            return

        import re
        pat = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
        idx = self.index.setdefault(name, {})
        for i in range(0, len(chunk_ids), 100):
            chunk = b",".join(chunk_ids[i:i + 100]).decode()
            try:
                typ, msg = m.fetch(chunk, "(BODY.PEEK[HEADER.FIELDS (FROM)])")
            except Exception:
                continue
            if typ != "OK":
                continue
            for part in msg:
                if not isinstance(part, tuple):
                    continue
                addr = pat.search(part[1].decode("utf-8", "ignore").lower())
                mm = re.match(rb"(\d+)", part[0] or b"")
                if addr and mm:
                    idx.setdefault(addr.group(0), []).append(mm.group(1))
        self.pos[name] = pos + len(chunk_ids)

    def find_ids(self, name, addr, max_scan=6000):
        addr = (addr or "").lower()
        idx = self.index.get(name, {})
        while addr not in idx and self.pos.get(name, 0) < min(len(self._ids(name)), max_scan):
            self._scan_chunk(name)
            idx = self.index.get(name, {})
        return idx.get(addr, [])

    def build_index(self, name):
        """兼容旧调用：把整个邮箱（最多 3000 封）扫一遍"""
        while self.pos.get(name, 0) < min(len(self._ids(name)), 3000):
            self._scan_chunk(name, 500)
        return self.index.get(name, {})

    def fetch_latest(self, name, addr, others=None):
        """取这个发件人的邮件：先在自己邮箱找，找不到再扫其他业务员邮箱（转发过来也算）"""
        raw = self._fetch_from(name, addr)
        if raw:
            return raw
        for other in (others or []):
            if other == name:
                continue
            raw = self._fetch_from(other, addr)
            if raw:
                return raw
        return None

    def _fetch_from(self, name, addr):
        m, _ = self.conn(name)
        if not m:
            return None
        ids = self.find_ids(name, addr)
        if not ids:
            return None
        best, best_len = None, 0
        for uid in ids[-6:]:
            try:
                typ, msg = m.fetch(uid, "(BODY.PEEK[])")
                if typ != "OK" or not msg or not msg[0]:
                    continue
                raw = msg[0][1]
                parsed = _parse_full_email(raw)
                body = parsed.get("body_text") or ""
                if len(body.strip()) < 40:
                    body = _html_to_text(parsed.get("body_html") or "")
                if len(body) > best_len:
                    best, best_len = raw, len(body)
            except Exception:
                continue
        return best

    def close(self):
        for m in self.conns.values():
            try:
                m.logout()
            except Exception:
                pass


async def main(limit):
    from dbmysql.caozuo import init_db_pool
    await init_db_pool()

    creds = load_creds()
    rows = await pending(limit)
    print(f"待补 {len(rows)} 个邮箱客户", flush=True)

    inbox = Inbox(creds)
    others = list(creds.keys())
    ok = skipped = failed = 0
    t0 = time.time()

    for i, r in enumerate(rows, 1):
        phone = r["phone_number"]
        addr = (r["email"] or "").strip().lower()
        who = r["recipient"] or ""
        raw = inbox.fetch_latest(who, addr, others)
        if not raw:
            skipped += 1
            print(f"[{i}/{len(rows)}] {addr} → 邮箱里没有/取不到", flush=True)
            continue
        try:
            parsed = _parse_full_email(raw)
            body = parsed.get("body_text") or ""
            if len(body.strip()) < 40:
                body = _html_to_text(parsed.get("body_html") or "")
            res = await summarize_email_to_customer(
                phone, parsed.get("subject", ""), body, from_email=addr)
            # MySQL 连接被回收时重试一次
            if res.get("state") == "failed" and "Lost connection" in str(res.get("reason")):
                from dbmysql import caozuo as _cz
                try:
                    if _cz.db_pool:
                        _cz.db_pool.close()
                        await _cz.db_pool.wait_closed()
                except Exception:
                    pass
                await _cz.init_db_pool()
                res = await summarize_email_to_customer(
                    phone, parsed.get("subject", ""), body, from_email=addr)
            if res.get("state") == "ok":
                ok += 1
                print(f"[{i}/{len(rows)}] {addr} ✅ {res.get('details','')[:50]}", flush=True)
            else:
                skipped += 1
                print(f"[{i}/{len(rows)}] {addr} ⏭ {res.get('state')} "
                      f"{res.get('reason','')}", flush=True)
        except Exception as e:
            failed += 1
            print(f"[{i}/{len(rows)}] {addr} ❌ {type(e).__name__}: {str(e)[:60]}", flush=True)

    inbox.close()
    print(f"\n完成：成功 {ok}，跳过 {skipped}，失败 {failed}，耗时 {time.time()-t0:.0f}s", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    asyncio.run(main(args.limit or None))
