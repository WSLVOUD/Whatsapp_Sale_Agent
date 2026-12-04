import asyncio

from common_func import client_data


async def main():
    await client_data.init_db_pool()
    import app as app_module
    import uvicorn

    await uvicorn.Server(uvicorn.Config(
        app_module.app, host="127.0.0.1", port=6101,
        lifespan="off", log_level="warning")).serve()


asyncio.run(main())
