"""Phase 25 · business 商机数据访问（从 client_data 抽出的独立模块）。"""
from typing import Optional

import aiomysql
from fastapi import HTTPException

from common_func.pmodels import (
    BusinessInsertRequest,
    BusinessListItem,
    BusinessUpdateRequest,
)
from repositories.exceptions import EntityNotFoundError


async def insert_business(data: BusinessInsertRequest) -> dict:
    try:
        from repositories.business_repository import BusinessRepository
        new_id = await BusinessRepository().insert(data)
        return {"status": "success", "id": new_id}
    except aiomysql.Error as e:
        raise HTTPException(status_code=500, detail=f"数据库插入失败: {str(e)}")


async def query_business(page: int = 1, page_size: int = 100,
                          recipient: Optional[str] = None,
                          state: Optional[str] = None,
                          search: Optional[str] = None) -> dict:
    try:
        from repositories.business_repository import BusinessRepository
        total_count, rows = await BusinessRepository().query_page(
            page, page_size, recipient, state, search)
        total_pages = max(1, (total_count + page_size - 1) // page_size)
        data: list[BusinessListItem] = []
        for row in rows:
            data.append(BusinessListItem(
                id=row["id"],
                order_name=row["order_name"],
                company=row.get("company"),
                pushname=row["pushname"],
                type_label=row.get("type_label"),
                create_at=str(row["create_at"]) if row.get("create_at") else "",
                recipient=row["recipient"],
                state=row.get("state"),
                stage=row.get("stage"),
                win_rate=row.get("win_rate"),
                expected_amount=row.get("expected_amount"),
                deal_amount=row.get("deal_amount"),
                remarks=row.get("remarks"),
            ))
        return {"status": "success", "page": page, "page_size": page_size,
                "total_count": total_count, "total_pages": total_pages,
                "data": data}
    except aiomysql.Error as e:
        raise HTTPException(status_code=500, detail=f"数据库查询失败: {str(e)}")


async def update_business(business_id: int, data: BusinessUpdateRequest) -> dict:
    try:
        updates: dict = {}
        for field in ("order_name", "company", "pushname", "type_label",
                      "recipient", "state", "stage", "win_rate",
                      "expected_amount", "deal_amount", "remarks"):
            value = getattr(data, field, None)
            if value is not None:
                updates[field] = value
        if not updates:
            return {"status": "success", "message": "没有需要更新的字段", "updated": False}
        from repositories.business_repository import BusinessRepository
        affected = await BusinessRepository().update_fields(business_id, updates)
        if affected > 0:
            return {"status": "success", "message": "更新成功", "updated": True}
        raise HTTPException(status_code=404, detail=f"未找到 id={business_id} 的商机记录")
    except EntityNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except aiomysql.Error as e:
        raise HTTPException(status_code=500, detail=f"数据库更新失败: {str(e)}")


async def delete_business(business_id: int) -> dict:
    try:
        from repositories.business_repository import BusinessRepository
        affected = await BusinessRepository().delete(business_id)
        if affected > 0:
            return {"status": "success", "message": "删除成功"}
        raise HTTPException(status_code=404, detail=f"未找到 id={business_id} 的商机记录")
    except aiomysql.Error as e:
        raise HTTPException(status_code=500, detail=f"数据库删除失败: {str(e)}")
