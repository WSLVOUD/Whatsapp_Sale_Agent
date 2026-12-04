"""自动捞起公海（Phase 36 v2：开关 + 每 24 小时定时）。

业务员在工作台打开开关并填数量后：
  1. 打开那一刻立即捞一次（让设置马上生效，不用等一天）；
  2. 之后由后台调度器每 24 小时自动执行，关闭开关即停止；
  3. 每次按公海列表顺序（`return_time DESC`，最近退回优先）取 N 个客户，
     排除群聊/新闻号，逐个复用 `follow_state_api.impl_set_state` 落到「激活客户」；
  4. 公海暂时没客户时 1 小时后再试，不白等 24 小时。

设置存 `auto_claim_settings`（每人一行）；SQL 在 repositories，本模块只编排。
"""
from __future__ import annotations

from dbmysql.pmodels import SetStateRequest
from dbmysql.repositories import auto_claim_settings_repository as settings_repo
from dbmysql.repositories import public_sea_auto_claim_repository as repo

MAX_COUNT = 20
DEFAULT_COUNT = 5
RUN_INTERVAL_SECONDS = 24 * 3600
RETRY_INTERVAL_SECONDS = 3600
# 不允许使用「自动捞起公海」的账号（按业务员名，忽略大小写）。
# 后端强制：接口拒绝 + 调度器跳过，前端只是隐藏按钮。
BLOCKED_RECIPIENTS = {"sam"}


def is_blocked(recipient: str) -> bool:
    return (recipient or "").strip().lower() in BLOCKED_RECIPIENTS


def _fail(response: str, **extra) -> dict:
    out = {"state": "failed", "response": response, "claimed": [], "failed": [],
           "count": 0}
    out.update(extra)
    return out


def _time_text(value) -> str:
    if not value:
        return ""
    try:
        return value.strftime("%Y-%m-%d %H:%M")
    except AttributeError:
        return str(value)[:16]


def _clamp_count(value) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return DEFAULT_COUNT
    if n < 1:
        return DEFAULT_COUNT
    return min(n, MAX_COUNT)


async def read_settings(recipient: str) -> dict:
    """前端显示开关状态、数量、下次执行时间。"""
    recipient = (recipient or "").strip()
    if is_blocked(recipient):
        return {
            "allowed": False,
            "enabled": False,
            "count": DEFAULT_COUNT,
            "auto_activation": False,
            "next_at": "",
            "last_run_at": "",
            "max_count": MAX_COUNT,
            "remaining_public": 0,
        }
    row = None
    if recipient:
        try:
            row = await settings_repo.get(recipient)
        except Exception as e:
            print(f"[自动捞起] 读取设置失败（按关闭处理）: {e}")
    try:
        remaining_public = await repo.count_public_sea()
    except Exception as e:
        print(f"[自动捞起] 统计公海失败（按 0 处理）: {e}")
        remaining_public = 0
    return {
        "allowed": True,
        "enabled": bool(row and row.get("enabled")),
        "count": _clamp_count(row.get("count")) if row else DEFAULT_COUNT,
        "auto_activation": bool(row and row.get("auto_activation")),
        "next_at": _time_text(row.get("next_run_at")) if row else "",
        "last_run_at": _time_text(row.get("last_run_at")) if row else "",
        "max_count": MAX_COUNT,
        "remaining_public": remaining_public,
    }


async def _auto_enable_activation(recipient: str, phone: str) -> bool:
    """捞起成功后立即把客户切到激活客户AI（失败不影响捞起本身）。"""
    try:
        from services.follow_agent_mode import impl_write_agent_mode
        result = await impl_write_agent_mode(phone, "activation", recipient)
        if isinstance(result, dict) and result.get("state") == "success":
            return True
        print(f"[自动捞起] {phone} 接入激活客户AI失败: "
              f"{(result or {}).get('response')}")
    except Exception as e:
        print(f"[自动捞起] {phone} 接入激活客户AI异常: {type(e).__name__}: {e}")
    return False


async def _do_claim(recipient: str, count: int,
                    auto_activation: bool = False) -> dict:
    """真正执行一次批量捞起（不碰设置/排期）。"""
    rows = await repo.pick_candidates(count)
    if not rows:
        return _fail("公海里暂时没有可捞起的客户")

    # 延迟导入：避免 services 之间的循环依赖（follow_state_api 也依赖本包的服务）。
    from services.follow_state_api import impl_set_state

    claimed: list[dict] = []
    failed: list[dict] = []
    activated = 0
    for row in rows:
        phone = row.get("phone_number") or ""
        try:
            result = await impl_set_state(SetStateRequest(
                phone=phone, state=1, recipient=recipient))
        except Exception as e:
            print(f"[自动捞起] {phone} 失败: {type(e).__name__}: {e}")
            failed.append({"phone_number": phone, "reason": str(e)[:120]})
            continue
        if isinstance(result, dict) and result.get("state") == "success":
            claimed.append({"phone_number": phone,
                            "pushname": row.get("pushname") or ""})
            if auto_activation and await _auto_enable_activation(recipient, phone):
                activated += 1
        else:
            reason = str((result or {}).get("response") or "")[:120]
            failed.append({"phone_number": phone, "reason": reason or "捞起失败"})

    if not claimed:
        return _fail("这批客户都没捞起成功，稍后重试", failed=failed)

    message = f"已自动捞起 {len(claimed)} 个客户，已放入「激活客户」"
    if auto_activation:
        message += f"，已自动接入激活客户AI {activated} 个"
    if failed:
        message += f"（{len(failed)} 个失败）"
    return {"state": "success", "response": message, "claimed": claimed,
            "failed": failed, "count": len(claimed), "activated": activated}


async def save_settings(recipient: str, enabled, count,
                        auto_activation=False) -> dict:
    """保存开关/数量/是否自动接激活AI；从「关」切到「开」时立即执行一次。"""
    recipient = (recipient or "").strip()
    auto_activation = bool(auto_activation)
    if not recipient:
        return _fail("缺少业务员，无法保存自动捞起设置")
    if is_blocked(recipient):
        return _fail("当前账号不允许使用自动捞起公海")

    try:
        n = int(count)
    except (TypeError, ValueError):
        return _fail("捞起数量必须是数字")
    if n < 1 or n > MAX_COUNT:
        return _fail(f"捞起数量需在 1–{MAX_COUNT} 之间")

    existing = await settings_repo.get(recipient)
    was_enabled = bool(existing and existing.get("enabled"))
    # 24 小时窗口：上次执行后 next_run_at 还没到（seconds_until_next > 0）时，
    # 关掉再打开只能恢复开关，不能再捞一次。
    within_window = bool(
        existing
        and existing.get("next_run_at")
        and existing.get("seconds_until_next") is not None
        and int(existing.get("seconds_until_next") or 0) > 0)

    if not enabled:
        await settings_repo.save(recipient, False, n, auto_activation)
        return {"state": "success", "response": "已关闭自动捞起，不再自动执行",
                "claimed": [], "count": 0,
                "settings": await read_settings(recipient)}

    if was_enabled:
        # 已开启时只改数量/激活AI设置，不立刻再捞（排期不变，下次执行用新设置）。
        await settings_repo.save(recipient, True, n, auto_activation)
        return {"state": "success", "response": "已更新设置，下次执行生效",
                "claimed": [], "count": 0,
                "settings": await read_settings(recipient)}

    if within_window:
        # 距上次执行还不到 24 小时：只恢复开关，沿用原排期，不重复捞。
        await settings_repo.save(recipient, True, n, auto_activation)
        next_text = _time_text(existing.get("next_run_at"))
        return {"state": "success",
                "response": f"已重新开启；距上次执行不足 24 小时，本次不重复捞取，"
                            f"下次执行：{next_text}",
                "claimed": [], "count": 0,
                "settings": await read_settings(recipient)}

    # 首次开启，或距上次执行已满 24 小时：先占好下次排期，再立即执行一次。
    await settings_repo.save(recipient, True, n, auto_activation,
                             next_in_seconds=RUN_INTERVAL_SECONDS)
    result = await _do_claim(recipient, n, auto_activation)
    next_in = (RUN_INTERVAL_SECONDS if result.get("count")
               else RETRY_INTERVAL_SECONDS)
    await settings_repo.mark_run(recipient, next_in)

    if result.get("count"):
        _extra = (f"，已自动接入激活客户AI {result.get('activated', 0)} 个"
                  if auto_activation else "")
        result["response"] = (f"已开启自动捞起，并立即捞起 {result['count']} 个客户"
                             f"{_extra}；之后每 24 小时自动执行")
    else:
        result["response"] = (f"已开启自动捞起；{result.get('response') or '暂时没有可捞起的客户'}，"
                             f"1 小时后再试")
    result["settings"] = await read_settings(recipient)
    return result


async def run_due() -> list[dict]:
    """调度器调用：执行所有已到点的设置，并排下一次。"""
    rows = await settings_repo.list_due()
    results: list[dict] = []
    for row in rows:
        recipient = (row.get("recipient") or "").strip()
        if not recipient:
            continue
        auto_activation = bool(row.get("auto_activation"))
        if is_blocked(recipient):
            # 历史遗留的开启状态：直接停掉，避免调度器一直跳过。
            try:
                await settings_repo.save(recipient, False,
                                         _clamp_count(row.get("count")),
                                         auto_activation)
            except Exception as e:
                print(f"[自动捞起] {recipient} 关闭受限账号失败: {e}")
            print(f"[自动捞起] {recipient} 在禁止名单里，已跳过并关闭")
            continue
        count = _clamp_count(row.get("count"))
        try:
            result = await _do_claim(recipient, count, auto_activation)
        except Exception as e:
            print(f"[自动捞起] {recipient} 定时执行失败: {type(e).__name__}: {e}")
            result = _fail(f"执行失败：{str(e)[:120]}")
        next_in = (RUN_INTERVAL_SECONDS if result.get("count")
                   else RETRY_INTERVAL_SECONDS)
        try:
            await settings_repo.mark_run(recipient, next_in)
        except Exception as e:
            print(f"[自动捞起] {recipient} 更新排期失败: {type(e).__name__}: {e}")
        print(f"[自动捞起] 定时执行 {recipient}：{result.get('response')}"
              f"（下次 {next_in // 3600} 小时后）")
        results.append({"recipient": recipient, "state": result.get("state"),
                        "count": result.get("count", 0),
                        "response": result.get("response", "")})
    return results
