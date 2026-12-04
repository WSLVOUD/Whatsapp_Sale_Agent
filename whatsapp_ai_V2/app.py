#                       _oo0oo_
#                      o8888888o
#                      88" . "88
#                      (| -_- |)
#                      0\  =  /0
#                    ___/`---'\___
#                  .' \\|     |// '.
#                 / \\|||  :  |||// \
#                / _||||| -:- |||||- \
#               |   | \\\  -  /// |   |
#               | \_|  ''\---/''  |_/ |
#               \  .-\__  `-`  ___/-. /
#             ___`. .'  /--.--\  `. . __
#          ."" '<  `.___\_<|>_/___.'  >'"".
#         | | :  `- \`.;`\ _ /`;.`/ - ` : | |
#         \  \ \   `-. \_\_\ /_\_/-`   / /
#          \_\_`-.___`-.___\_____/___.-`___.-'__
#             `=---='
#
#         佛祖保佑       永无BUG   永不宕机

from fastapi import FastAPI, Depends, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException
from api.chat import chat_router
from api.client import user_router
from api.dbchat import db_router
from api.dbchat_stats import db_stats_router
from api.dbchat_sales import db_sales_router
from api.dbchat_offline import db_offline_router
from api.dbchat_history import db_history_router
from api.dbchat_sync import db_sync_router
from api.dbchat_email import db_email_router
from api.dbchat_email_report import db_email_report_router
from api.dbchat_manage import db_manage_router
from api.dbchat_create import db_create_router
from api.durable import db_durable_router
from api.resumes import ds_router
from api.inquiry import inquiry_router
from api.auth import auth_router, get_current_user
from api.crm_internal import crm_internal_router
from api.crm_internal_write import crm_write_router
from api.provider_ack_v2 import db_ack_router
from api.email_service import email_router
from contextlib import asynccontextmanager
from common_func.client_data import init_db_pool, close_db_pool
from common_func.redis_client import init_redis_pool, close_redis_pool  # 新建 redis 客户端模块
from starlette.middleware.base import BaseHTTPMiddleware
import ipaddress
import os as _os
from pathlib import Path

#允许的IP和网段
ALLOWED_NETWORKS = [
    ipaddress.ip_network("113.89.0.0/16"),   # 深圳电信段
    ipaddress.ip_network("127.0.0.0/8"),      # 本机
    ipaddress.ip_network("::1/128"),          # IPv6本机
    ipaddress.ip_network("192.168.0.0/16"),   # 内网
    ipaddress.ip_network("10.0.0.0/8"),       # 内网
    ipaddress.ip_network("172.16.0.0/12"),    # ⭐ Docker 网段（包含 172.17.0.0/16）
]

def is_allowed_ip(ip: str) -> bool:
    """检查IP是否在允许列表中"""
    try:
        ip_obj = ipaddress.ip_address(ip)
        for network in ALLOWED_NETWORKS:
            if ip_obj in network:
                return True
        return False
    except ValueError:
        return False

# 自定义IP过滤中间件
class IPFilterMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        client_ip = request.client.host
        
        # 检查是否允许
        if not is_allowed_ip(client_ip):
            print(f"拒绝访问: {client_ip}")
            return JSONResponse(
                status_code=403,
                content={
                    "detail": f"Access denied. Your IP: {client_ip}",
                    "error": "Forbidden"
                }
            )
        
        return await call_next(request)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Phase 28：测试环境启动前 fail-closed 校验
    import sys
    from pathlib import Path
    _base = Path(__file__).resolve().parent
    _repo = str(_base if (_base / "config").is_dir() else _base.parent)
    if _repo not in sys.path:
        sys.path.insert(0, _repo)
    import config as _config
    _local_cfg = str(_base / "config")
    if _local_cfg not in _config.__path__:
        _config.__path__.insert(0, _local_cfg)
    from config.bootstrap import bootstrap
    _settings = bootstrap()
    # 启动时执行
    await init_db_pool()      # MySQL 连接池
    await init_redis_pool()   # Redis 连接池
    print("✅ 应用启动完成 - MySQL + Redis 连接池已初始化")

    # 启动时清空所有「上锁」标记：
    # 上一次进程被杀/重启时，正在处理的客户锁不会自己释放，
    # 之后这个客户每条消息都会卡在 n8n 的「上锁」节点等到超时。
    try:
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        _n = await LegacyClientRepository().release_all_locks()
        if _n:
            print(f"[锁] 启动清理：释放了 {_n} 个残留的上锁标记")
    except Exception as _le:
        print(f"[锁] 启动清理失败（不影响主服务）: {_le}")

    # 消息对账：补回 webhook 没收到的消息（停机/丢包时）
    try:
        from common_func.msg_reconcile import start as start_msg_reconcile
        start_msg_reconcile()
    except Exception as _e:
        print(f"[对账] 启动失败（不影响主服务）: {_e}")
    # Durable inbox shadow worker（Phase 2）：只做 claim/lease/DLQ 验证，不触发 AI
    try:
        from common_func.durable_worker import start as start_durable_worker
        start_durable_worker()
    except Exception as _e:
        print(f"[durable-worker] 启动失败（不影响主服务）: {_e}")
    yield
    # 关闭时执行
    await close_db_pool()     # MySQL 连接池关闭
    await close_redis_pool()  # Redis 连接池关闭
    print("✅ 应用关闭完成 - 所有连接池已清理")
    
#规范的接口，返回都会是json格式  但自用就直接返回能用的格式
app = FastAPI(title="WhatsApp接口", lifespan=lifespan)

#app.add_middleware(IPFilterMiddleware)


# 添加CORS中间件 - 解决跨域问题
import pathlib as _pl
try:
    import config as _cfg_mod
    _cfg_local = _pl.Path(__file__).resolve().parent / "config"
    if _cfg_local.is_dir() and str(_cfg_local) not in _cfg_mod.__path__:
        _cfg_mod.__path__.insert(0, str(_cfg_local))
except Exception:
    pass
from config.settings import load_settings as _load_settings
_cors_origins = [o.strip() for o in _load_settings().misc.cors_origins.split(",") if o.strip()]
if not _cors_origins:
    # Phase 10：默认只允许本地开发来源，生产通过 CORS_ALLOW_ORIGINS 显式配置
    _cors_origins = [
        "http://localhost:5173", "http://127.0.0.1:5173",
        "http://localhost:8080", "http://127.0.0.1:8080",
    ]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],  # 允许所有HTTP方法
    allow_headers=["*"],  # 允许所有请求头
)

app.include_router(chat_router)
app.include_router(user_router)
app.include_router(db_router)
app.include_router(db_stats_router)
app.include_router(db_sales_router)
app.include_router(db_offline_router)
app.include_router(db_history_router)
app.include_router(db_sync_router)
app.include_router(db_email_router)
app.include_router(db_email_report_router)
app.include_router(db_manage_router)
app.include_router(db_create_router)
app.include_router(db_durable_router)
app.include_router(ds_router)
app.include_router(email_router)
app.include_router(auth_router)                                               # 认证接口（无需登录）
app.include_router(inquiry_router, dependencies=[Depends(get_current_user)])  # 业务接口（需登录）
app.include_router(crm_internal_router)                                       # Phase 3 CRM 内部只读接口
app.include_router(crm_write_router)                                          # Phase 7 CRM 内部写接口
app.include_router(db_ack_router)                                             # Phase 5 回执去重 v2


class SPAStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            accept = Request(scope).headers.get("accept", "")
            if exc.status_code != 404 or "text/html" not in accept or Path(path).suffix:
                raise
            return await super().get_response("index.html", scope)


# 后端提供前端构建产物；使用绝对路径，不依赖启动命令所在目录。
FRONTEND_DIST = Path(__file__).resolve().parent / "frontend" / "dist"
app.mount("/", SPAStaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
