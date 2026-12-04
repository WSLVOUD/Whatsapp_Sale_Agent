"""隔离库验证：跟踪反馈 36h 额度（不碰生产库、不发消息）。

用法（服务器，测试库）：
    WORKFLOW_DB_NAME=rag_flow_itest python tools/verify_followup_quota.py
"""
import asyncio
import os
import sys
from datetime import datetime, timedelta

_SERVICE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SERVICE not in sys.path:
    sys.path.insert(0, _SERVICE)

from dbmysql.caozuo import get_db_connection, init_db_pool, close_db_pool
from dbmysql.unit_of_work import UnitOfWork
from api import followup_quota as fq

PHONE = "ittest-quota@c.us"
REC = "ittest"


async def clean():
    async with UnitOfWork(get_db_connection) as uow:
        async with uow.cursor() as cur:
            await cur.execute(
                "DELETE FROM followup_send_log WHERE phone_number=%s", (PHONE,))
        await uow.commit()


async def age(task_id):
    async with UnitOfWork(get_db_connection) as uow:
        async with uow.cursor() as cur:
            await cur.execute(
                "UPDATE followup_send_log SET reserved_at=DATE_SUB(NOW(3), INTERVAL 37 HOUR),"
                " sent_at=DATE_SUB(NOW(3), INTERVAL 37 HOUR) WHERE task_id=%s",
                (task_id,))
        await uow.commit()


async def main():
    await init_db_pool()
    await fq.ensure_table()
    await clean()
    fails = []

    def check(name, cond):
        print(("PASS " if cond else "FAIL ") + name)
        if not cond:
            fails.append(name)

    ok, why = await fq.reserve(PHONE, REC, "t1", 2)
    check("两条额度内预留 2 段", ok and why == "reserved")

    ok, why = await fq.reserve(PHONE, REC, "t2", 1)
    check("第 3 条被拒绝", (not ok) and why == "followup_quota_exceeded")

    ok, why = await fq.reserve(PHONE, REC, "t1", 2)
    check("同任务重试幂等", ok and why == "already_reserved")

    await fq.mark_result("t1", 0, "success")
    await fq.mark_result("t1", 1, "failed")
    ok, why = await fq.reserve(PHONE, REC, "t2", 1)
    check("失败不占额度，可补发 1 条", ok and why == "reserved")

    await clean()
    await fq.reserve(PHONE, REC, "old", 2)
    await age("old")
    ok, why = await fq.reserve(PHONE, REC, "new", 2)
    check("超过 36 小时恢复额度", ok and why == "reserved")

    await clean()
    r = await asyncio.gather(
        fq.reserve(PHONE, REC, "c1", 2),
        fq.reserve(PHONE, REC, "c2", 2),
        return_exceptions=True)
    wins = [x for x in r if isinstance(x, tuple) and x[0]]
    check("并发只有一个任务成功", len(wins) == 1)

    await clean()
    await close_db_pool()
    print("RESULT:", "PASS" if not fails else ("FAIL " + ",".join(fails)))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
