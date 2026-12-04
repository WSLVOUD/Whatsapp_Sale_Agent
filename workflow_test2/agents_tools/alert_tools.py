"""Phase 25 · AI 提醒（从 sale_tool 抽出）。"""
import aiomysql

from services.agent_crm_service import AgentCrmService as _AgentCrmService


async def create_ai_alert(phone: str, recipient: str = "", pushname: str = "",
                          question: str = "", reason: str = "", summary: str = "",
                          message_id: str = "", message_time=None,
                          uow_factory=None):
    try:
        from dbmysql.caozuo import get_db_connection
        from dbmysql.unit_of_work import UnitOfWork

        def _new_uow():
            return UnitOfWork(get_db_connection)

        q = (question or "")[:2000]
        mid = (message_id or "")[:80]
        # Phase 34.9：去重查询 + 回填/插入在同一事务，成功只提交一次。
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor() as cursor:
                from dbmysql.repositories import ai_alert_repository as _repo
                if q.strip():
                    _dup = await _repo.find_unresolved(cursor, phone, recipient, q)
                    if _dup:
                        if mid and not (_dup[1] or ""):
                            await _repo.set_message_id(cursor, _dup[0], mid, message_time)
                            await uow.commit()
                        print(f"[AI提醒] 重复提醒已跳过：{phone} / {q[:50]!r}")
                        return True

                await _repo.insert_alert(
                    cursor, phone, recipient or None, pushname or None,
                    q, (summary or reason or "")[:2000], mid or None, message_time)
                await uow.commit()
                return True
    except Exception as e:
        print(f"[AI提醒] 写入失败: {e}")
        return False


async def get_ai_alerts(recipient: str = "", include_resolved: bool = False,
                        limit: int = 100):
    if not recipient:
        raise ValueError("业务账号缺失，拒绝读取未隔离的 AI 提醒")
    try:
        from dbmysql.caozuo import get_db_connection
        sql = """
            SELECT a.id, a.phone_number, a.recipient, a.pushname, a.question, a.summary,
                   a.created_at, a.resolved, a.message_id, a.message_time
            FROM ai_alert a
            WHERE 1 = 1
        """
        params = []
        sql += " AND a.recipient = %s"
        params.append(recipient)
        if not include_resolved:
            sql += " AND a.resolved = 0"
        sql += " ORDER BY a.id DESC LIMIT %s"
        params.append(int(limit))

        async with get_db_connection() as connection:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(sql, tuple(params))
                rows = await cursor.fetchall()
                states = {}
                phones = [r["phone_number"] for r in rows if r.get("phone_number")]
                if phones:
                    try:
                        states = await _AgentCrmService().business_states(phones)
                    except Exception as se:
                        print(f"[AI提醒] 查客户状态失败（不影响列表）: {se}")
                return [{
                    "id": r["id"],
                    "phone_number": r["phone_number"],
                    "recipient": r["recipient"] or "",
                    "pushname": r["pushname"] or "",
                    "question": r["question"] or "",
                    "summary": r["summary"] or "",
                    "created_at": (r["created_at"].strftime("%Y-%m-%d %H:%M:%S")
                                   if r["created_at"] else ""),
                    "resolved": int(r["resolved"] or 0),
                    "state_follow": states.get(r["phone_number"], 0),
                } for r in rows]
    except Exception as e:
        print(f"[AI提醒] 读取失败: {e}")
        return []


async def resolve_all_ai_alerts(recipient: str, uow_factory=None):
    """一键清除当前业务员名下所有未处理提醒；返回清除条数。"""
    recipient = str(recipient or "").strip()
    if not recipient:
        return 0
    try:
        from dbmysql.caozuo import get_db_connection
        from dbmysql.unit_of_work import UnitOfWork

        def _new_uow():
            return UnitOfWork(get_db_connection)

        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor(aiomysql.DictCursor) as cursor:
                from dbmysql.repositories import ai_alert_repository as _repo
                n = await _repo.resolve_all_by_recipient(cursor, recipient)
                await uow.commit()
                return n
    except Exception as e:
        print(f"[AI提醒] 一键清除失败: {e}")
        return 0


async def resolve_ai_alert(alert_id: int, uow_factory=None):
    try:
        from dbmysql.caozuo import get_db_connection
        from dbmysql.unit_of_work import UnitOfWork

        def _new_uow():
            return UnitOfWork(get_db_connection)

        # Phase 34.9：读取 + 两条 resolve 更新在同一事务，只提交一次。
        async with (uow_factory or _new_uow)() as uow:
            async with uow.cursor(aiomysql.DictCursor) as cursor:
                await cursor.execute(
                    "SELECT phone_number, question FROM ai_alert WHERE id = %s",
                    (int(alert_id),))
                row = await cursor.fetchone()
                from dbmysql.repositories import ai_alert_repository as _repo
                await _repo.resolve_by_id(cursor, int(alert_id))
                if row and (row.get("question") or "").strip():
                    await _repo.resolve_by_question(
                        cursor, row["phone_number"], row["question"])
                await uow.commit()
                return True
    except Exception as e:
        print(f"[AI提醒] 标记失败: {e}")
        return False
