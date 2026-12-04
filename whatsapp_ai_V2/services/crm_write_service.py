"""CRM 内部写接口的 Service 层（6001）。

Phase 21 §6.2：为真正存在业务语义的写操作建立 Service：

* AI 开关（含 client_infos 兼容同步）
* agent_mode / followup_state / profile 确认
* 人工接管（set / clear）
* 客户创建、客户状态多表同步、sales 记录
* 公海转入、老表状态同步

职责边界：

* 参数业务校验、状态机合法性、调用顺序由本层决定；
* 单表 SQL 仍由 Repository 执行；
* 不依赖 FastAPI / API 层，不返回 HTTP 状态码；
* 用 ``CrmWriteRejected`` / ``CrmWriteFailed`` 表达业务拒绝与写入失败，
  由 API 层映射为原有 ``ok=false`` + reason 契约。

迁移原则：只移动职责，不改变任何 SQL、事务边界或返回语义。
"""
from __future__ import annotations

import logging
from typing import Optional

import aiomysql

from common_func.db_infra import get_db_connection

logger = logging.getLogger(__name__)

VALID_AGENT_MODES = ("turing", "followup", "post_deal", "activation")


class CrmWriteError(Exception):
    """Service 层写入异常基类。"""


class CrmWriteRejected(CrmWriteError):
    """业务规则拒绝（记录不存在 / 未关联 / 状态不允许）。"""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


class CrmWriteFailed(CrmWriteError):
    """写入过程失败（数据库异常等）。"""

    def __init__(self, reason: str = "write_failed"):
        self.reason = reason
        super().__init__(reason)


class CrmWriteService:
    """CRM 写用例。默认使用仓库模块级函数；可注入 repository 便于测试。"""

    def __init__(self, repository=None, state_repository=None,
                 connection_factory=None):
        if repository is None:
            from repositories import crm_write_repository as repository  # noqa: WPS433
        if state_repository is None:
            from repositories import customer_state_repository as state_repository  # noqa: WPS433
        self._repo = repository
        self._state_repo = state_repository
        self._connection_factory = connection_factory

    def _connect(self):
        return (self._connection_factory or get_db_connection)()

    async def set_customer_profile(self, phone: str, profile_type: str = "",
                                   confidence: float = 0, stage: str = "",
                                   concern: str = "", risk: str = "",
                                   next_action: str = "", reason: str = "",
                                   msg_count=None) -> bool:
        """画像写入：有 profile_type 时整行 upsert，否则只更新 msg_count。

        业务规则（从 Repository 移入）：无 profile_type 且无 msg_count 时拒绝；
        各文本字段按库表长度截断；单连接单 commit。
        """
        phone = (phone or "").strip()
        if not phone:
            raise CrmWriteRejected("no_identity")
        if not profile_type and msg_count is None:
            raise CrmWriteRejected("invalid_param")
        try:
            from repositories.crm_customer_write_repository import upsert_customer_profile
            async with self._connect() as conn:
                async with conn.cursor(aiomysql.DictCursor) as cur:
                    await upsert_customer_profile(
                        cur, phone, profile_type=profile_type,
                        confidence=confidence, stage=stage, concern=concern,
                        risk=risk, next_action=next_action, reason=reason,
                        msg_count=msg_count)
                await conn.commit()
        except CrmWriteError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("customer_profile 失败: %s: %s", type(exc).__name__, exc)
            raise CrmWriteFailed("write_failed") from exc
        return True

    # ---------------- AI 状态 / 模式 ----------------

    async def set_ai_state(self, phone: str, recipient: str, enabled: int) -> bool:
        phone = (phone or "").strip()
        if not phone:
            raise CrmWriteRejected("no_identity")
        try:
            ok = await self._repo.set_ai_state(phone, (recipient or "").strip(),
                                               enabled)
        except Exception as exc:  # noqa: BLE001
            logger.warning("ai_state 失败: %s: %s", type(exc).__name__, exc)
            raise CrmWriteFailed("write_failed") from exc
        if not ok:
            raise CrmWriteRejected("rejected")
        return True

    async def set_agent_mode(self, phone: str, recipient: str, mode: str) -> bool:
        phone = (phone or "").strip()
        if not phone or mode not in VALID_AGENT_MODES:
            raise CrmWriteRejected("invalid_param")
        try:
            ok = await self._repo.set_agent_mode(phone, (recipient or "").strip(),
                                                 mode)
        except Exception as exc:  # noqa: BLE001
            logger.warning("agent_mode 失败: %s: %s", type(exc).__name__, exc)
            raise CrmWriteFailed("write_failed") from exc
        if not ok:
            raise CrmWriteRejected("rejected")
        return True

    async def set_agent_mode_global(self, phone: str, mode: str) -> bool:
        phone = (phone or "").strip()
        if not phone or mode not in VALID_AGENT_MODES:
            raise CrmWriteRejected("invalid_param")
        try:
            ok = await self._repo.set_agent_mode_global(phone, mode)
        except Exception as exc:  # noqa: BLE001
            logger.warning("agent_mode_global 失败: %s: %s", type(exc).__name__, exc)
            raise CrmWriteFailed("write_failed") from exc
        if not ok:
            raise CrmWriteRejected("rejected")
        return True

    async def set_followup_state_global(self, phone: str, enabled: int) -> bool:
        phone = (phone or "").strip()
        if not phone:
            raise CrmWriteRejected("invalid_param")
        try:
            ok = await self._repo.set_followup_state_global(phone, enabled)
        except Exception as exc:  # noqa: BLE001
            logger.warning("followup_state_global 失败: %s: %s", type(exc).__name__, exc)
            raise CrmWriteFailed("write_failed") from exc
        if not ok:
            raise CrmWriteRejected("rejected")
        return True

    async def set_followup_state(self, phone: str, recipient: str,
                                 enabled: int) -> bool:
        phone = (phone or "").strip()
        if not phone:
            raise CrmWriteRejected("no_identity")
        try:
            ok = await self._repo.set_followup_state(phone, (recipient or "").strip(),
                                                     enabled)
        except Exception as exc:  # noqa: BLE001
            logger.warning("followup_state 失败: %s: %s", type(exc).__name__, exc)
            raise CrmWriteFailed("write_failed") from exc
        if not ok:
            raise CrmWriteRejected("profile_not_confirmed_or_unlinked")
        return True

    async def confirm_profile(self, phone: str, confirmed: int) -> bool:
        phone = (phone or "").strip()
        if not phone:
            raise CrmWriteRejected("no_identity")
        return bool(await self._repo.set_profile_confirmed(phone, confirmed))

    async def disable_customer_ai(self, phone: str, recipient: str) -> None:
        phone, recipient = self._require_contact(phone, recipient)
        try:
            await self._repo.disable_ai_state(phone, recipient)
        except Exception as exc:  # noqa: BLE001
            logger.warning("customer_ai_disable 失败: %s: %s", type(exc).__name__, exc)
            raise CrmWriteFailed("write_failed") from exc

    async def force_customer_ai(self, phone: str, recipient: str) -> None:
        phone, recipient = self._require_contact(phone, recipient)
        try:
            await self._repo.force_ai_state(phone, recipient)
        except Exception as exc:  # noqa: BLE001
            logger.warning("customer_ai_force 失败: %s: %s", type(exc).__name__, exc)
            raise CrmWriteFailed("write_failed") from exc

    # ---------------- 人工接管 ----------------

    async def set_takeover(self, phone: str, recipient: str, action: str = "set",
                           by: str = "", reason: str = "manual") -> bool:
        phone, recipient = self._require_contact(phone, recipient)
        if action == "clear":
            return bool(await self._state_repo.clear_takeover(phone, recipient))
        return bool(await self._state_repo.set_takeover(
            phone, recipient, (by or "").strip() or recipient, reason))

    # ---------------- 客户 / 状态 / 公海 / sales ----------------

    async def create_customer(self, phone: str, recipient: str, pushname=None,
                              state: int = 0, country=None) -> bool:
        phone, recipient = self._require_contact(phone, recipient)
        try:
            ok = await self._repo.insert_customer_record(
                phone, recipient, pushname, state, country)
        except Exception as exc:  # noqa: BLE001
            logger.warning("customer_create 失败: %s: %s", type(exc).__name__, exc)
            raise CrmWriteFailed("write_failed") from exc
        return bool(ok)

    async def update_customer_state(self, phone: str, state: int,
                                    recipient: Optional[str] = None) -> bool:
        phone = (phone or "").strip()
        if not phone:
            raise CrmWriteRejected("no_identity")
        try:
            ok = await self._repo.update_state_by_phone(
                state, phone, (recipient or "").strip() or None)
        except Exception as exc:  # noqa: BLE001
            logger.warning("customer_state_multi 失败: %s: %s", type(exc).__name__, exc)
            raise CrmWriteFailed("write_failed") from exc
        return bool(ok)

    async def insert_sales_record(self, phone: str, pushname: str, recipient: str,
                                  state: int = 0) -> bool:
        phone, recipient = self._require_contact(phone, recipient)
        try:
            ok = await self._repo.insert_sales_record(phone, pushname, recipient, state)
        except Exception as exc:  # noqa: BLE001
            logger.warning("sales_record_insert 失败: %s: %s", type(exc).__name__, exc)
            raise CrmWriteFailed("write_failed") from exc
        return bool(ok)

    async def move_to_highseas(self, phone: str, recipient: str) -> bool:
        phone, recipient = self._require_contact(phone, recipient)
        try:
            ok = await self._repo.insert_highseas(phone, recipient)
        except Exception as exc:  # noqa: BLE001
            logger.warning("highseas_insert 失败: %s: %s", type(exc).__name__, exc)
            raise CrmWriteFailed("write_failed") from exc
        return bool(ok)

    async def ensure_recipient_state(self, phone: str, recipient: str) -> bool:
        phone, recipient = self._require_contact(phone, recipient)
        try:
            ok = await self._repo.ensure_recipient_state(phone, recipient)
        except Exception as exc:  # noqa: BLE001
            logger.warning("ensure_recipient_state 失败: %s: %s",
                           type(exc).__name__, exc)
            raise CrmWriteFailed("write_failed") from exc
        return bool(ok)

    async def sync_legacy_state(self, phone: str) -> None:
        phone = (phone or "").strip()
        if not phone:
            raise CrmWriteRejected("no_identity")
        try:
            await self._repo.sync_legacy_state(phone)
        except Exception as exc:  # noqa: BLE001
            logger.warning("legacy_state_sync 失败: %s: %s", type(exc).__name__, exc)
            raise CrmWriteFailed("write_failed") from exc

    @staticmethod
    def _require_contact(phone: str, recipient: str):
        phone = (phone or "").strip()
        recipient = (recipient or "").strip()
        if not phone or not recipient:
            raise CrmWriteRejected("invalid_param")
        return phone, recipient
