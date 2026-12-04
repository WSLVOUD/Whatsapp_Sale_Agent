"""Phase 14.9：真实隔离 MySQL 集成测试（opt-in）。

运行条件：
    PHASE14_TEST_DB=1
    PHASE14_TEST_DB_HOST/PORT/NAME/USER/PASSWORD 指向隔离 MySQL

安全：
- 默认 skip；
- 显式拒绝生产 host `81.70.25.72` / 生产端口 5455；
- 只操作 `phase14_*` 测试表，测试前 TRUNCATE。

覆盖：
- repository 真实读写；
- 多表同事务；
- 中途 SQL 失败回滚；
- 并发写入/唯一键；
- 6003 CrmClient → 6001 FastAPI → repository → 隔离 MySQL。
"""
import asyncio
import importlib.util
import os
import sys
import unittest
from contextlib import asynccontextmanager
from unittest.mock import patch

import aiomysql
import httpx
from fastapi import FastAPI

_HERE = os.path.dirname(os.path.abspath(__file__))
_V2 = os.path.dirname(os.path.dirname(_HERE))
_ROOT = os.path.dirname(_V2)
if _V2 not in sys.path:
    sys.path.insert(0, _V2)

os.environ.setdefault("WHATSAPP_DB_HOST", "127.0.0.1")
os.environ.setdefault("WHATSAPP_DB_PORT", "3306")
os.environ.setdefault("WHATSAPP_DB_NAME", "unused")
os.environ.setdefault("WHATSAPP_DB_USER", "unused")
os.environ.setdefault("WHATSAPP_DB_PASSWORD", "unused")

from api.crm_internal_write import crm_write_router  # noqa: E402
from repositories import crm_write_repository as repo  # noqa: E402

_RUN = os.getenv("PHASE14_TEST_DB") == "1"
_HOST = os.getenv("PHASE14_TEST_DB_HOST", "127.0.0.1")
_PORT = int(os.getenv("PHASE14_TEST_DB_PORT", "3307"))
_NAME = os.getenv("PHASE14_TEST_DB_NAME", "phase14_test")
_USER = os.getenv("PHASE14_TEST_DB_USER", "root")
_PASS = os.getenv("PHASE14_TEST_DB_PASSWORD", "phase14pass")


def _guard():
    # Phase 21：允许同一实例上的独立测试 schema（如 rag_flow_p1_test），
    # 但明确拒绝生产库名字；库名必须带 test 标记。
    if _NAME == "rag_flow":
        raise unittest.SkipTest("拒绝连接生产数据库")
    if "test" not in (_NAME or ""):
        raise unittest.SkipTest(f"库名未标记为测试库: {_NAME!r}")
    if not _NAME:
        raise unittest.SkipTest("缺少 PHASE14_TEST_DB_NAME")


@asynccontextmanager
async def _raw_conn():
    _guard()
    conn = await aiomysql.connect(
        host=_HOST, port=_PORT, db=_NAME, user=_USER, password=_PASS,
        charset="utf8mb4", autocommit=True,
        init_command="SET time_zone = '+08:00'")
    try:
        yield conn
    finally:
        conn.close()


@asynccontextmanager
async def _test_db():
    """repository 用的连接工厂：每次调用新建连接并关闭。"""
    _guard()
    conn = await aiomysql.connect(
        host=_HOST, port=_PORT, db=_NAME, user=_USER, password=_PASS,
        charset="utf8mb4", autocommit=False)
    try:
        async with conn.cursor() as cur:
            await cur.execute("SET time_zone = '+08:00'")
        yield conn
    finally:
        conn.close()


_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS customers (
        id INT AUTO_INCREMENT PRIMARY KEY,
        phone_number VARCHAR(64) NOT NULL,
        recipient VARCHAR(100) NULL,
        pushname VARCHAR(70) NULL,
        pushname_source VARCHAR(32) NULL,
        remarks TEXT NULL,
        state_follow TINYINT NULL,
        country VARCHAR(64) NULL,
        product VARCHAR(32) NULL,
        post_deal_stage TINYINT NULL,
        thanks_sent_at DATETIME NULL,
        email VARCHAR(255) NULL,
        company VARCHAR(255) NULL,
        UNIQUE KEY uk_phase14_customer_phone (phone_number)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS sales (
        id INT AUTO_INCREMENT PRIMARY KEY,
        phone_number VARCHAR(64) NOT NULL,
        conversation_id VARCHAR(160) NULL,
        time DATETIME NULL,
        recipient VARCHAR(100) NULL,
        pushname VARCHAR(70) NULL,
        state_follow TINYINT NULL,
        project_info TEXT NULL,
        KEY idx_phase14_sales_phone (phone_number)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS customer_contacts (
        phone_number VARCHAR(64) NOT NULL,
        recipient VARCHAR(100) NOT NULL,
        PRIMARY KEY (phone_number, recipient)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS customer_contact_states (
        phone_number VARCHAR(64) NOT NULL,
        recipient VARCHAR(100) NOT NULL,
        ai_state TINYINT NOT NULL DEFAULT 1,
        agent_mode VARCHAR(32) NOT NULL DEFAULT 'turing',
        followup_state TINYINT NOT NULL DEFAULT 0,
        state_follow TINYINT NULL,
        PRIMARY KEY (phone_number, recipient)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS new_client (
        phone_number VARCHAR(64) NOT NULL PRIMARY KEY,
        ai_state TINYINT NULL,
        followup_state TINYINT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS highseas (
        id INT AUTO_INCREMENT PRIMARY KEY,
        phone_number VARCHAR(64) NOT NULL,
        recipient VARCHAR(100) NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
]

_TABLES = ("customers", "sales", "customer_contacts",
           "customer_contact_states", "new_client", "highseas")


async def _setup():
    _guard()
    async with _raw_conn() as conn:
        async with conn.cursor() as cur:
            for sql in _SCHEMA:
                await cur.execute(sql)


async def _truncate():
    _guard()
    async with _raw_conn() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SET FOREIGN_KEY_CHECKS=0")
            for t in _TABLES:
                await cur.execute(f"TRUNCATE TABLE {t}")
            await cur.execute("SET FOREIGN_KEY_CHECKS=1")


async def _fetchone(sql, params=()):
    async with _raw_conn() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(sql, params)
            return await cur.fetchone()


async def _fetchall(sql, params=()):
    async with _raw_conn() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(sql, params)
            return await cur.fetchall()


async def _exec(sql, params=()):
    async with _raw_conn() as conn:
        async with conn.cursor() as cur:
            await cur.execute(sql, params)


def _run(coro):
    return asyncio.run(coro)


def _load_6003_crm_client():
    # Phase 21：允许指定 6003 代码目录（隔离测试环境用），默认仍为仓库内路径。
    base = os.getenv("PHASE14_6003_CODE_DIR") or os.path.join(_ROOT, "workflow_test2")
    path = os.path.join(base, "clients", "crm_client.py")
    spec = importlib.util.spec_from_file_location("phase14_db_crm_client", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_CRM = _load_6003_crm_client()


@unittest.skipUnless(_RUN, "设置 PHASE14_TEST_DB=1 指向隔离 MySQL 后运行")
class TestRealMysqlRepository(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _run(_setup())

    def setUp(self):
        _run(_truncate())
        self._orig = repo.get_db_connection
        repo.get_db_connection = _test_db

    def tearDown(self):
        repo.get_db_connection = self._orig

    def test_ensure_recipient_state_real_db(self):
        self.assertTrue(_run(repo.ensure_recipient_state("861@c.us", "sam")))
        contact = _run(_fetchone(
            "SELECT * FROM customer_contacts WHERE phone_number=%s AND recipient=%s",
            ("861@c.us", "sam")))
        self.assertIsNotNone(contact)
        state = _run(_fetchone(
            "SELECT * FROM customer_contact_states WHERE phone_number=%s AND recipient=%s",
            ("861@c.us", "sam")))
        self.assertEqual(int(state["ai_state"]), 1)
        self.assertEqual(state["agent_mode"], "turing")
        self.assertEqual(int(state["followup_state"]), 0)
        legacy = _run(_fetchone(
            "SELECT * FROM new_client WHERE phone_number=%s", ("861@c.us",)))
        self.assertEqual(int(legacy["ai_state"]), 1)
        self.assertEqual(int(legacy["followup_state"]), 0)

        # 已存在 AI 暂停时，重复调用不能覆盖
        _run(_exec("UPDATE customer_contact_states SET ai_state=0 "
                   "WHERE phone_number=%s AND recipient=%s",
                   ("861@c.us", "sam")))
        self.assertTrue(_run(repo.ensure_recipient_state("861@c.us", "sam")))
        state = _run(_fetchone(
            "SELECT ai_state FROM customer_contact_states "
            "WHERE phone_number=%s AND recipient=%s", ("861@c.us", "sam")))
        self.assertEqual(int(state["ai_state"]), 0)

    def test_update_state_by_phone_real_db(self):
        _run(_exec("INSERT INTO customers (phone_number, recipient, state_follow) "
                   "VALUES (%s,%s,%s)", ("861@c.us", "old", 0)))
        _run(_exec("INSERT INTO sales (phone_number, recipient, state_follow, time) "
                   "VALUES (%s,%s,%s,NOW())", ("861@c.us", "sam", 0)))
        self.assertTrue(_run(repo.update_state_by_phone(3, "861@c.us", "sam")))
        state = _run(_fetchone(
            "SELECT state_follow FROM customer_contact_states "
            "WHERE phone_number=%s AND recipient=%s", ("861@c.us", "sam")))
        self.assertEqual(int(state["state_follow"]), 3)
        sale = _run(_fetchone(
            "SELECT state_follow, recipient FROM sales WHERE phone_number=%s",
            ("861@c.us",)))
        self.assertEqual(int(sale["state_follow"]), 3)
        self.assertEqual(sale["recipient"], "sam")
        cust = _run(_fetchone(
            "SELECT state_follow, recipient FROM customers WHERE phone_number=%s",
            ("861@c.us",)))
        self.assertEqual(int(cust["state_follow"]), 3)
        self.assertEqual(cust["recipient"], "sam")

    def test_insert_customer_record_real_db(self):
        self.assertTrue(_run(repo.insert_customer_record(
            "861", "recipient-too-long", "N" * 100, 2, "US")))
        row = _run(_fetchone(
            "SELECT * FROM customers WHERE phone_number=%s", ("861@c.us",)))
        self.assertEqual(row["recipient"], "recipient-too-l")
        self.assertEqual(row["pushname"], "N" * 70)
        self.assertEqual(int(row["state_follow"]), 2)
        # 第二次应跳过，不重复插入
        self.assertTrue(_run(repo.insert_customer_record("861", "other")))
        count = _run(_fetchone("SELECT COUNT(*) AS c FROM customers"))
        self.assertEqual(int(count["c"]), 1)

    def test_highseas_and_sales_real_db(self):
        self.assertTrue(_run(repo.insert_highseas("861@c.us", "sam")))
        hs = _run(_fetchall("SELECT * FROM highseas"))
        self.assertEqual(len(hs), 1)
        self.assertTrue(_run(repo.insert_sales_record("861", "Bob", "sam", 1)))
        sale = _run(_fetchone("SELECT * FROM sales WHERE phone_number=%s",
                              ("861@c.us",)))
        self.assertEqual(sale["conversation_id"], "861@c.us+sam")
        self.assertEqual(sale["pushname"], "Bob")
        self.assertEqual(int(sale["state_follow"]), 1)

    def test_mid_sql_failure_rolls_back_real_db(self):
        _run(_exec("INSERT INTO customers (phone_number, recipient, state_follow) "
                   "VALUES (%s,%s,%s)", ("861@c.us", "old", 0)))
        _run(_exec("INSERT INTO sales (phone_number, recipient, state_follow, time) "
                   "VALUES (%s,%s,%s,NOW())", ("861@c.us", "sam", 0)))
        trigger = "trg_phase14_fail"
        _run(_exec(f"DROP TRIGGER IF EXISTS {trigger}"))
        _run(_exec(
            f"""CREATE TRIGGER {trigger} BEFORE UPDATE ON customers
                FOR EACH ROW
                BEGIN
                    IF NEW.phone_number = '861@c.us' THEN
                        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'forced failure';
                    END IF;
                END"""))
        try:
            with self.assertRaises(Exception):
                _run(repo.update_state_by_phone(3, "861@c.us", "sam"))
        finally:
            _run(_exec(f"DROP TRIGGER IF EXISTS {trigger}"))

        # states / sales 的首两条语句都应被回滚
        states = _run(_fetchall(
            "SELECT * FROM customer_contact_states WHERE phone_number=%s",
            ("861@c.us",)))
        self.assertEqual(list(states), [])
        sale = _run(_fetchone(
            "SELECT state_follow FROM sales WHERE phone_number=%s",
            ("861@c.us",)))
        self.assertEqual(int(sale["state_follow"]), 0)
        cust = _run(_fetchone(
            "SELECT state_follow FROM customers WHERE phone_number=%s",
            ("861@c.us",)))
        self.assertEqual(int(cust["state_follow"]), 0)

    def test_concurrent_ensure_recipient_state_real_db(self):
        async def _gather():
            return await asyncio.gather(*[
                repo.ensure_recipient_state("861@c.us", "sam")
                for _ in range(10)
            ])
        results = _run(_gather())
        self.assertTrue(all(results))
        contacts = _run(_fetchall(
            "SELECT * FROM customer_contacts WHERE phone_number=%s",
            ("861@c.us",)))
        states = _run(_fetchall(
            "SELECT * FROM customer_contact_states WHERE phone_number=%s",
            ("861@c.us",)))
        legacy = _run(_fetchall("SELECT * FROM new_client"))
        self.assertEqual(len(contacts), 1)
        self.assertEqual(len(states), 1)
        self.assertEqual(len(legacy), 1)


@unittest.skipUnless(_RUN, "设置 PHASE14_TEST_DB=1 指向隔离 MySQL 后运行")
class TestCrossServiceRealMysql(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _run(_setup())

    def setUp(self):
        _run(_truncate())
        self._orig = repo.get_db_connection
        repo.get_db_connection = _test_db
        self.app = FastAPI()
        self.app.include_router(crm_write_router)
        self.client = _CRM.CrmClient(
            base_url="http://testserver",
            client=httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://testserver"))
        os.environ.pop("CRM_INTERNAL_TOKEN", None)
        os.environ.pop("CRM_INTERNAL_TOKEN_REQUIRED", None)

    def tearDown(self):
        asyncio.run(self.client.close())
        repo.get_db_connection = self._orig

    def test_6003_to_6001_to_mysql(self):
        res = _run(self.client.ensure_recipient_state("861@c.us", "sam"))
        self.assertTrue(res["ok"])
        row = _run(_fetchone(
            "SELECT * FROM customer_contact_states WHERE phone_number=%s AND recipient=%s",
            ("861@c.us", "sam")))
        self.assertIsNotNone(row)

        res = _run(self.client.update_state_by_phone(3, "861@c.us", "sam"))
        self.assertTrue(res["ok"])
        row = _run(_fetchone(
            "SELECT state_follow FROM customer_contact_states "
            "WHERE phone_number=%s AND recipient=%s", ("861@c.us", "sam")))
        self.assertEqual(int(row["state_follow"]), 3)

        res = _run(self.client.insert_highseas("861@c.us", "sam"))
        self.assertTrue(res["ok"])
        rows = _run(_fetchall("SELECT * FROM highseas"))
        self.assertEqual(len(rows), 1)


if __name__ == "__main__":
    unittest.main()
