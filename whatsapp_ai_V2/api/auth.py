"""
认证模块 —— JWT 登录 / 验证 / 自动登录
"""
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import APIRouter, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel

# ---- 配置 ----
from config.settings import load_settings
SECRET_KEY = load_settings().security.auth_secret_key
if not SECRET_KEY:
    # Phase 10：不再硬编码 JWT 密钥；生产必须设置 AUTH_SECRET_KEY
    SECRET_KEY = secrets.token_urlsafe(32)
    print("[auth] AUTH_SECRET_KEY 未设置，使用进程内随机密钥（生产必须配置）")
ALGORITHM = "HS256"
TOKEN_EXPIRE_DAYS = 30  # 30 天过期，方便长期使用

USERS_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "users.json")

security = HTTPBearer(auto_error=False)

auth_router = APIRouter(prefix="/api", tags=["认证"])


# ---- 数据模型 ----

class LoginRequest(BaseModel):
    username: str
    password: str


class UserInfo(BaseModel):
    username: str
    name: str
    email: str = ""
    whatsapp: str = ""
    role: str = "user"   # admin / user


class LoginResponse(BaseModel):
    status: str
    token: str
    user: UserInfo


# ---- 工具函数 ----

def load_users() -> list[dict]:
    """从 users.json 加载用户列表"""
    with open(USERS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def authenticate_user(username: str, password: str) -> Optional[dict]:
    """明文密码校验，返回用户 dict 或 None"""
    users = load_users()
    for u in users:
        if u["username"] == username and u["password"] == password:
            return u
    return None


def create_access_token(data: dict) -> str:
    """生成 JWT token，30 天过期"""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(days=TOKEN_EXPIRE_DAYS)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> Optional[dict]:
    """解码 JWT token，无效或过期返回 None"""
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError:
        return None


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> UserInfo:
    """
    FastAPI 依赖：从 Authorization header 提取并校验 JWT，返回当前用户。
    未登录或 token 无效 → 401。
    """
    if not credentials:
        raise HTTPException(status_code=401, detail="未登录，请先登录")
    payload = decode_token(credentials.credentials)
    if payload is None:
        raise HTTPException(status_code=401, detail="token 无效或已过期，请重新登录")
    return UserInfo(
        username=payload["sub"],
        name=payload["name"],
        email=payload.get("email", ""),
        whatsapp=payload.get("whatsapp", ""),
        role=payload.get("role", "user"),
    )


# ---- 路由 ----

@auth_router.post("/login", response_model=LoginResponse, summary="用户登录")
async def login(data: LoginRequest):
    """
    用户名 + 明文密码登录，返回 JWT token（30 天有效）。
    前端将 token 存入 localStorage，后续请求自动携带。
    """
    user = authenticate_user(data.username, data.password)
    if not user:
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    token = create_access_token({
        "sub": user["username"],
        "name": user["name"],
        "email": user.get("email", ""),
        "whatsapp": user.get("whatsapp", ""),
        "role": user.get("role", "user"),
    })

    return LoginResponse(
        status="success",
        token=token,
        user=UserInfo(
            username=user["username"],
            name=user["name"],
            email=user.get("email", ""),
            whatsapp=user.get("whatsapp", ""),
            role=user.get("role", "user"),
        ),
    )


@auth_router.get("/me", response_model=LoginResponse, summary="获取当前用户（自动登录）")
async def get_me(current_user: UserInfo = Depends(get_current_user)):
    """
    用已存储的 token 验证身份，用于页面刷新后自动登录。
    同时返回新的 token（续期）。
    """
    new_token = create_access_token({
        "sub": current_user.username,
        "name": current_user.name,
        "email": current_user.email,
        "whatsapp": current_user.whatsapp,
        "role": current_user.role,
    })
    return LoginResponse(
        status="success",
        token=new_token,
        user=current_user,
    )
