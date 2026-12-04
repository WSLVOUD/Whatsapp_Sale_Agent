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
import os as _os
for _k in ("NO_PROXY", "no_proxy"):
    _cur = _os.environ.get(_k, "")
    _need = "api.deepseek.com"
    if _need not in _cur:
        _os.environ[_k] = (_cur + "," + _need).strip(",")
try:
    # 本地 openai 版本兼容补丁（缺失也不影响启动，服务器版本匹配时用不到）
    import openai_usage_patch  # noqa: F401
except ImportError:
    pass
from fastapi import FastAPI, Form, WebSocket, WebSocketDisconnect, Request
from fastapi.responses import RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from api.myteam import agents_router
from api.message_send import message_router
from api.media_proxy import media_router
from api.follow_system import follow_router, generate_token
from api.email_system import email_router, start_email_monitor
from api.websocket import manager
from contextlib import asynccontextmanager
from dbmysql.caozuo import init_db_pool, close_db_pool
import os
import json
from starlette.middleware.base import BaseHTTPMiddleware
import ipaddress
import base64
import hashlib
import hmac
from time import time
from api.follow_system import verify_token

# ===== 兼容 6001（whatsapp_ai_V2）的登录 JWT =====
# React 前端在 6001 登录（/api/login），拿的是 6001 的 JWT（PyJWT HS256）；
# 而本服务用的是自己的 HMAC token。之前调用 /follower/* 从公网访问会被
# IP 白名单挡成 403（前端 catch 掉 → 数据永远空）。这里在 HMAC 验证失败后再验一次 6001 的 JWT。
import pathlib as _pathlib
try:
    import config as _config_top
    _local_top = _pathlib.Path(__file__).resolve().parent / "config"
    if _local_top.is_dir() and str(_local_top) not in _config_top.__path__:
        _config_top.__path__.insert(0, str(_local_top))
except Exception:
    pass
from config.settings import load_settings as _load_settings_top

_W = _load_settings_top().web
JWT_SECRET_6001 = _W.jwt_secret_6001
if not JWT_SECRET_6001:
    print("[auth] JWT_SECRET_6001 未配置：6001 JWT 兼容验证将拒绝所有 token（生产必须配置）")


def verify_6001_jwt(token: str):
    """校验 6001 的 HS256 JWT，成功返回用户名，失败返回 None（不依赖 PyJWT）

    Phase 22：不再使用代码内默认密钥；`JWT_SECRET_6001` 未配置时 fail-closed。
    """
    try:
        secret = (JWT_SECRET_6001 or "").strip()
        if not secret or not token or token.count(".") != 2:
            return None
        head, payload, sig = token.split(".")
        header = json.loads(base64.urlsafe_b64decode(head + "=" * (-len(head) % 4)))
        if not isinstance(header, dict) or header.get("alg") != "HS256":
            return None
        expected = hmac.new(
            secret.encode("utf-8"),
            f"{head}.{payload}".encode("utf-8"),
            hashlib.sha256,
        ).digest()
        actual = base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4))
        if not hmac.compare_digest(expected, actual):
            return None
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if not isinstance(data, dict):
            return None
        exp = data.get("exp")
        if exp and int(exp) < int(time()):
            return None
        return data.get("sub") or data.get("name") or data.get("username")
    except Exception:
        return None

# 允许的IP和网段（仅对无 token 的请求生效）
ALLOWED_NETWORKS = [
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

# 无需 token 且跳过 IP 检查的路径（完全公开）
IP_FILTER_EXEMPT = {"/login", "/health", "/docs", "/openapi.json"}
PUBLIC_FRONTEND_PATHS = {
    "/",
    "/login.html",
    "/index.html",
    "/email.html",
    "/public-sea.html",
    "/ai-chat.html",
}

# 需要 token 才能访问的文档测试接口
DOCS_TEST_PATHS = {"/docs", "/openapi.json"}

# 登录 token 有效期（小时）。滑动续期：每次通过鉴权的请求都会换发新 token，
# 所以只要页面还在用（CRM 会定时轮询），就不会因为过期而 403。
TOKEN_TTL_HOURS = 8
TOKEN_TTL_SECONDS = TOKEN_TTL_HOURS * 3600

def extract_token(request: Request) -> str | None:
    """从请求中提取 token（优先 query 参数，其次 Authorization header）"""
    token = request.query_params.get("token")
    if token:
        return token
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:]
    return None

# 自定义中间件：有合法 token → 放行；无 token → IP 白名单校验
class IPFilterMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path

        # 公开路径直接放行（包括 docs 和 openapi.json）
        if path in IP_FILTER_EXEMPT:
            return await call_next(request)

        # 前端页面及静态资源需要先对未登录用户开放，API 仍由 IP/token 规则保护。
        if request.method in {"GET", "HEAD"} and (
            path in PUBLIC_FRONTEND_PATHS
            or path.startswith(("/css/", "/js/"))
            # 媒体代理：<img>/<iframe>/<a download> 这些子资源请求没法带 token，
            # 必须放行 GET；信任边界在代理自己身上（只允许 UltraMsg / S3 白名单域名、
            # 仅 GET、有体积上限）。否则公网 IP 的图片、PDF 预览、下载全部 403。
            or path == "/media/proxy"
            # CRM 前端用的只读接口：客户画像 / 项目详情中文
            or path in {"/agents/customer_profile", "/agents/project_info_cn"}
        ):
            return await call_next(request)

        # 有合法 token → 直接放行（登录用户从任意 IP 均可访问）
        # 并做「滑动续期」：下发一个新 token，前端写回 localStorage，
        # 避免页面开满 8 小时后 token 过期 → 落到 IP 白名单 → 公网 IP 被 403。
        token = extract_token(request)
        # 先按本服务的 HMAC token 验证；失败再试 6001 的 JWT（React 前端用的是这个）
        user = verify_token(token) if token else None
        if not user and token:
            user = verify_6001_jwt(token)
        if user:
            response = await call_next(request)
            try:
                fresh = generate_token(user, expires_in_hours=TOKEN_TTL_HOURS)
                response.headers["X-Renewed-Token"] = fresh
                response.headers["X-Token-Exp"] = str((int(time()) + TOKEN_TTL_SECONDS) * 1000)
                response.headers["Access-Control-Expose-Headers"] = "X-Renewed-Token, X-Token-Exp"
            except Exception as _renew_err:
                print(f"[token续期] 失败（不影响本次请求）: {_renew_err}")
            return response

        # 无合法 token → 检查 IP 白名单（拦截爬虫/扫描器）
        client_ip = request.client.host
        if not is_allowed_ip(client_ip):
            print(f"拒绝访问: {client_ip} -> {path}")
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
    # Phase 28：测试环境启动前 fail-closed 校验（不加载 .env，不做默认回退）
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
    await init_db_pool()
    try:
        from agent_runtime import lifecycle as _rt_lifecycle
        _rt_lifecycle.startup()
    except Exception as _re:
        print(f"[runtime] 启动失败（忽略）: {_re}")
    # 开场白发出后 2 分钟客户没回复 → 自动发案例视频（覆盖全部业务员）
    try:
        from api.greeting_autovideo import start as start_greeting_autovideo
        start_greeting_autovideo()
    except Exception as _e:
        print(f"[开场视频] 启动失败（忽略）: {_e}")
    # 跟踪反馈 AI 的主动跟进（客户沉默太久就主动跟一条）
    try:
        from api.followup_scheduler import start as start_followup_scheduler
        start_followup_scheduler()
    except Exception as _e:
        print(f"[主动跟进] 启动失败（忽略）: {_e}")
    # Outbox sender（默认关闭，Phase 4 灰度时再打开）
    try:
        from dbmysql.outbox_worker import start as start_outbox_worker
        start_outbox_worker()
    except Exception as _e:
        print(f"[outbox-worker] 启动失败（忽略）: {_e}")
    # 自动捞起公海：每 60s 检查每个业务员的开关是否到点
    try:
        from services.auto_claim_scheduler import start as start_auto_claim_scheduler
        start_auto_claim_scheduler()
    except Exception as _e:
        print(f"[自动捞起] 启动失败（忽略）: {_e}")
    print("应用启动完成")
    yield
    # 关闭时执行
    try:
        from agent_runtime import lifecycle as _rt_lifecycle
        _rt_lifecycle.shutdown()
    except Exception:
        pass
    await close_db_pool()
    # Phase 15.7：释放进程级共享 CrmClient（幂等；失败不影响退出）
    try:
        from clients.crm_client import close_shared_crm_client
        await close_shared_crm_client()
    except Exception as _ce:
        print(f"[crm] 关闭共享客户端失败（忽略）: {_ce}")
    print("应用关闭完成")


# 规范的接口，返回都会是json格式 但自用就直接返回能用的格式
app = FastAPI(title="Turing后端接口", lifespan=lifespan)

# 添加IP过滤中间件（放在CORS之前，先过滤IP）
app.add_middleware(IPFilterMiddleware)

# 添加CORS中间件 - 解决跨域问题
_cors_origins = [o.strip() for o in _W.cors_allow_origins.split(",") if o.strip()]
if not _cors_origins:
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

# 自定义 /docs 路由，限制只能查看文档不能测试接口
@app.get("/docs", include_in_schema=False)
async def custom_swagger_ui():
    """
    自定义 Swagger UI 页面，禁止测试接口功能
    """
    return get_swagger_ui_html(
        openapi_url="/openapi.json",
        title="Turing API 文档（只读）",
        swagger_js_url="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui-bundle.js",
        swagger_css_url="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui.css",
        # 通过 JavaScript 禁用 "Try it out" 按钮
        swagger_ui_parameters={
            "defaultModelsExpandDepth": -1,  # 默认不展开模型
            "docExpansion": "list",          # 默认展开为列表
            "tryItOutEnabled": False,        # 禁用 "Try it out" 功能
        }
    )

# 注册路由
app.include_router(agents_router)
app.include_router(message_router)
app.include_router(media_router)
app.include_router(follow_router)
app.include_router(email_router)
# IFP 专用 Agent（独立账号 instance195048 用，走 /ifp/sales）
from api.ifp_agent import ifp_router
app.include_router(ifp_router)

# 邮箱客户资料回填（历史邮件 → 右栏项目信息）
from api.email_backfill import router as email_backfill_router
app.include_router(email_backfill_router)

# 前端静态文件由当前 FastAPI 服务提供

# 加载用户配置
users_file = os.path.join(os.path.dirname(__file__), "users.json")

def load_users():
    with open(users_file, "r", encoding="utf-8") as f:
        return json.load(f)

# WebSocket 聊天实时推送
@app.websocket("/ws/chat/{recipient}")
async def websocket_chat(websocket: WebSocket, recipient: str):
    await manager.connect(websocket, recipient)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket, recipient)

# 根路径重定向到同一服务的登录页面
@app.get("/")
async def root():
    return RedirectResponse(url="/login.html")

# 登录接口
@app.post("/login")
async def login(username: str = Form(...), password: str = Form(...)):
    users = load_users()
    for user in users:
        if user["username"] == username and user["password"] == password:
            token = generate_token(user['name'])

            # 管理员账号：role=admin（显式标记），可切换视角查看其他账号
            is_admin = user.get("role") == "admin"

            if is_admin:
                # 返回所有普通账号的完整配置（供前端切换视角）
                accounts = [
                    {
                        "name": u["name"],
                        "email_user": u.get("email_user", ""),
                        "instance_id": u.get("instance_id", ""),
                    }
                    for u in users if u.get("role") != "admin"
                ]
                return JSONResponse({
                    "success": True,
                    "redirect": f"/index.html?user={user['name']}",
                    "token": token,
                    "user": user['name'],
                    "is_admin": True,
                    "accounts": accounts,
                })

            # 返回相对路径，前端 JS 会基于前端服务器地址解析
            redirect_url = f"/{user['page']}?user={user['name']}"
            email_user = user.get("email_user", "")

            # 自动启动该业务员的邮件监听
            if email_user and user.get("email_auth_code"):
                start_email_monitor(user['name'])

            return JSONResponse({
                "success": True,
                "redirect": redirect_url,
                "token": token,
                "user": user['name'],
                "email_user": email_user,
                "instance_id": user.get("instance_id", ""),
            })
    return JSONResponse({"success": False, "message": "用户名或密码错误"})

# 修改密码接口
# 另一个系统（whatsapp_ai_V2）的账号配置文件，修改密码时同步更新，保证两系统共用账号密码
SECOND_USERS_FILE = "/home/ubuntu/whatsapp_ai_V2/users.json"

@app.post("/change_password")
async def change_password(username: str = Form(...), old_password: str = Form(...), new_password: str = Form(...)):
    users = load_users()
    for user in users:
        if user["username"] == username:
            if user["password"] != old_password:
                return JSONResponse({"success": False, "message": "旧密码错误"})
            if len(new_password) < 4:
                return JSONResponse({"success": False, "message": "新密码太短，至少4位"})
            user["password"] = new_password
            try:
                with open(users_file, "w", encoding="utf-8") as f:
                    json.dump(users, f, ensure_ascii=False, indent=2)
            except Exception as e:
                print(f"写入 users.json 失败: {e}")
                return JSONResponse({"success": False, "message": "保存失败，请稍后重试"})

            # 同步更新另一个系统的 users.json（同 username 的账号密码保持一致）
            sync_msg = ""
            try:
                if os.path.exists(SECOND_USERS_FILE):
                    with open(SECOND_USERS_FILE, "r", encoding="utf-8") as f:
                        second_users = json.load(f)
                    changed = False
                    for u in second_users:
                        if u.get("username") == username:
                            u["password"] = new_password
                            changed = True
                            break
                    if changed:
                        with open(SECOND_USERS_FILE, "w", encoding="utf-8") as f:
                            json.dump(second_users, f, ensure_ascii=False, indent=2)
                        sync_msg = "，另一系统已同步"
                    else:
                        sync_msg = "（另一系统无此账号，未同步）"
                else:
                    sync_msg = "（另一系统配置文件不存在，未同步）"
            except Exception as e:
                print(f"同步另一系统 users.json 失败: {e}")
                sync_msg = "（另一系统同步失败）"

            return JSONResponse({"success": True, "message": f"密码修改成功{sync_msg}，请使用新密码登录"})
    return JSONResponse({"success": False, "message": "用户名不存在"})

# 可选：添加一个健康检查接口
@app.get("/health")
async def health_check():
    return {"status": "ok", "message": "服务运行正常"}


FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "web", "frontend")

# 案例视频静态目录（只用于本地模拟测试；生产由 nginx 8080 提供）
#   优先读 VIDEO_DIR 环境变量
#   Linux 默认 /opt/nginx/video（服务器的视频目录）
#   Windows 默认 项目上一级的 videos 文件夹
if _W.video_dir:
    _VIDEO_DIR = _W.video_dir
elif os.name == "nt":
    _VIDEO_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "videos")
else:
    _VIDEO_DIR = "/opt/nginx/video"
try:
    if os.path.isdir(_VIDEO_DIR):
        app.mount("/video", StaticFiles(directory=_VIDEO_DIR), name="video")
        print(f"[静态] /video -> {_VIDEO_DIR}")
    else:
        print(f"[静态] /video 跳过（目录不存在）: {_VIDEO_DIR}")
except Exception as _e:
    print(f"[静态] /video 挂载失败（生产由 nginx 提供，可忽略）: {_e}")

# 本地测试：彩页 PDF 静态目录（生产由 nginx 8080 的 /pdf/ 提供）
#   BROCHURE_LOCAL_DIR 可覆盖，默认取项目上一级的 brochure_upload
BROCHURE_DIR = _W.brochure_dir or os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "brochure_upload")
try:
    if os.path.isdir(BROCHURE_DIR):
        app.mount("/pdf", StaticFiles(directory=BROCHURE_DIR), name="pdf")
        print(f"[静态] /pdf  -> {BROCHURE_DIR}")
    else:
        print(f"[静态] /pdf 跳过（目录不存在）: {BROCHURE_DIR}")
except Exception as _e:
    print(f"[静态] /pdf 挂载失败（生产由 nginx 提供，可忽略）: {_e}")

class _NoCacheHtmlStatic(StaticFiles):
    """静态资源缓存策略。

    FastAPI 的 StaticFiles 只给 ETag / Last-Modified，没有 Cache-Control，
    浏览器会按“启发式缓存”把 index.html 也缓存住 —— 于是前端改了 ?v= 版本号，
    用户刷新后拿到的还是旧 index.html + 旧 js，bug 看起来“没修好”。
    HTML 一律 no-cache（每次回源校验），带 ?v= 的静态资源允许长缓存。
    """

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        ctype = str(resp.headers.get("content-type") or "")
        if ctype.startswith("text/html"):
            resp.headers["Cache-Control"] = "no-cache, must-revalidate"
        else:
            resp.headers["Cache-Control"] = "public, max-age=3600"
        return resp


app.mount("/", _NoCacheHtmlStatic(directory=FRONTEND_DIR, html=True), name="frontend")

# ===== 客户发来 PDF → 自动生成 AI 提醒（后台轮询，不依赖 n8n）=====
try:
    from api.pdf_alert import start as _start_pdf_alert
    _start_pdf_alert()
except Exception as _e:
    print(f"[PDF提醒] 启动失败（忽略）: {_e}")

# ===== 聊了很多但项目信息还空着 → 自动从聊天总结补上 =====
try:
    from api.project_backfill import start as _start_project_backfill
    _start_project_backfill()
except Exception as _e:
    print(f"[项目补全] 启动失败（忽略）: {_e}")

# ===== 客户引用文件/图片时，CRM 引用块空着 → 后台补全引用内容 =====
try:
    from api.quote_fix import start as _start_quote_fix
    _start_quote_fix()
except Exception as _e:
    print(f"[引用补全] 启动失败（忽略）: {_e}")
