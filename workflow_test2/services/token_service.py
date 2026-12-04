"""登录 token 生成/校验（Phase 7 · Batch 5）。

Phase 31：密钥不再在导入时读取；调用时从统一 Settings 获取，
缺失即 fail-closed（抛错，而不是用空密钥继续签名）。
"""
import base64
import hashlib
import hmac
from time import time
from typing import Optional


def _secret_key() -> str:
    from config.settings import load_settings
    key = load_settings().security.auth_secret_key
    if not key:
        raise RuntimeError("AUTH_SECRET_KEY missing (fail-closed)")
    return key


def generate_token(user: str, expires_in_hours: int = 8) -> str:
    """生成带过期时间的 HMAC 签名 token"""
    key = _secret_key()
    expiry = int(time()) + expires_in_hours * 3600
    payload = f"{user}:{expiry}"
    signature = hmac.new(
        key.encode('utf-8'),
        payload.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    token = base64.urlsafe_b64encode(f"{payload}:{signature}".encode('utf-8')).decode('utf-8')
    return token


def verify_token(token: str) -> Optional[str]:
    """验证 token，返回用户名；无效/过期/签名不匹配/密钥缺失均返回 None"""
    try:
        key = _secret_key()
        decoded = base64.urlsafe_b64decode(token.encode('utf-8')).decode('utf-8')
        parts = decoded.split(':')
        if len(parts) != 3:
            return None
        user, expiry_str, signature = parts
        expiry = int(expiry_str)

        # 检查过期
        if time() > expiry:
            return None

        # 验证签名
        payload = f"{user}:{expiry}"
        expected_sig = hmac.new(
            key.encode('utf-8'),
            payload.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(signature, expected_sig):
            return None

        return user
    except Exception:
        return None
