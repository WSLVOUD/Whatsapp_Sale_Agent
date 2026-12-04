from redis.asyncio import ConnectionPool, Redis
from typing import Optional
import pathlib

try:
    import config as _config
    _local = pathlib.Path(__file__).resolve().parents[1] / "config"
    if _local.is_dir() and str(_local) not in _config.__path__:
        _config.__path__.insert(0, str(_local))
except Exception:
    pass
from config.settings import load_settings

_R = load_settings().redis
_redis_password = None if _R.auth_disabled else (_R.password or None)
REDIS_CONFIG = {
    "host": _R.host,
    "port": _R.port,
    "db": _R.db,
    "password": _redis_password,
    "decode_responses": True,  # 自动解码为字符串
    # 连接池配置（正确的参数）
    "max_connections": 20,     # 最大连接数
    "socket_timeout": 5,       # socket超时（秒）
    "socket_connect_timeout": 5,  # 连接超时
    "retry_on_timeout": True,  # 超时重试
    "health_check_interval": 30,  # 健康检查间隔（秒）
}

# 全局变量
redis_pool: Optional[ConnectionPool] = None
redis_client: Optional[Redis] = None

async def init_redis_pool():
    """初始化 Redis 连接池（应用启动时调用）"""
    global redis_pool, redis_client
    
    try:
        # 创建连接池（只使用支持的参数）
        connection_kwargs = {
            "host": REDIS_CONFIG["host"],
            "port": REDIS_CONFIG["port"],
            "db": REDIS_CONFIG["db"],
            "password": REDIS_CONFIG["password"],
            "decode_responses": REDIS_CONFIG["decode_responses"],
            "max_connections": REDIS_CONFIG["max_connections"],
            "socket_timeout": REDIS_CONFIG.get("socket_timeout"),
            "socket_connect_timeout": REDIS_CONFIG.get("socket_connect_timeout"),
            "retry_on_timeout": REDIS_CONFIG.get("retry_on_timeout", False),
            "health_check_interval": REDIS_CONFIG.get("health_check_interval", 0),
        }
        # 移除 None 值的参数
        connection_kwargs = {k: v for k, v in connection_kwargs.items() if v is not None}
        
        redis_pool = ConnectionPool(**connection_kwargs)
        
        # 创建 Redis 客户端
        redis_client = Redis(connection_pool=redis_pool)
        
        # 测试连接
        await redis_client.ping()
        
        # 获取 Redis 服务器信息
        info = await redis_client.info("server")
        print(f"✅ Redis 连接池初始化成功 - Redis版本: {info.get('redis_version')}")
        print(f"   - 最大连接数: {REDIS_CONFIG['max_connections']}")
        
        return redis_client
        
    except Exception as e:
        print(f"❌ Redis 连接池初始化失败: {str(e)}")
        raise

async def get_redis():
    """获取 Redis 客户端（用于业务代码）"""
    global redis_client
    if redis_client is None:
        raise RuntimeError("Redis 连接池未初始化，请先调用 init_redis_pool()")
    return redis_client

async def close_redis_pool():
    """关闭 Redis 连接池（应用关闭时调用）"""
    global redis_pool, redis_client
    
    if redis_client:
        await redis_client.close()  # 关闭客户端
        redis_client = None
    
    if redis_pool:
        await redis_pool.disconnect()  # 断开连接池
        redis_pool = None
        print("✅ Redis 连接池已关闭")

# 健康检查函数（可选）
async def redis_health_check():
    """检查 Redis 健康状态"""
    try:
        client = await get_redis()
        await client.ping()
        return {"status": "healthy", "redis": "connected"}
    except Exception as e:
        return {"status": "unhealthy", "error": str(e)}