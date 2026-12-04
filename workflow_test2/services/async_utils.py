"""同步/异步桥接工具（Phase 6 · Batch 6：消除 sale_tool ↔ ifp_video 循环依赖）。"""
import asyncio


def run_coro_sync(coro):
    """在同步函数里安全执行协程（已有事件循环时放到线程里跑）。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    import concurrent.futures as _cf
    with _cf.ThreadPoolExecutor(max_workers=1) as ex:
        return ex.submit(asyncio.run, coro).result()
