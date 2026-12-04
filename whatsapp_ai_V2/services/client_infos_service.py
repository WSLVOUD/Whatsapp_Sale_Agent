"""6001 · client_infos 最近询盘查询（从 dbchat 抽出，打破循环）。"""
from datetime import datetime, timedelta

from aiomysql import Error


async def get_two_days_client_infos():
    """client_infos 中最近 48 小时每个手机号最新一条。"""
    try:
        from repositories.customer.legacy_client_repository import LegacyClientRepository
        two_days_ago = datetime.now() - timedelta(hours=48)
        results = await LegacyClientRepository().get_recent_client_infos(two_days_ago)
        print(f"查询成功！共找到 {len(results)} 条最近两天内的记录")
        return results
    except Error as e:
        print(f"查询数据库失败: {e}")
        return []
