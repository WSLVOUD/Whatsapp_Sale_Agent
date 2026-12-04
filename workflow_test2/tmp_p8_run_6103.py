import asyncio

from dbmysql import caozuo


async def main():
    await caozuo.init_db_pool()
    import app as app_module
    import uvicorn

    await uvicorn.Server(uvicorn.Config(
        app_module.app, host="127.0.0.1", port=6103,
        lifespan="off", log_level="warning")).serve()


asyncio.run(main())
