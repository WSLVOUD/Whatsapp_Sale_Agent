"""Phase 15.8 测试专用：阻断 python-dotenv 读取生产 .env。

测试用 uvicorn 子进程启动 6001 / 6003 时，把这个目录放到 PYTHONPATH 最前面，
解释器会自动 import sitecustomize，从而在业务模块 import 之前把
``dotenv.load_dotenv`` 替换成 no-op。所有数据库 / Redis / Token 配置都必须由
测试显式注入的环境变量提供，避免误读工作区里的生产 .env。
"""
try:  # pragma: no cover - 仅在子进程启动时执行
    import dotenv

    dotenv.load_dotenv = lambda *args, **kwargs: False
except Exception:  # dotenv 未安装时无需处理
    pass
