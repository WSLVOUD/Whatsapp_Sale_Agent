"""Phase 25 · manage_clue 数据访问（从 client_data 抽出的独立模块）。"""
from typing import Optional

import aiomysql
from fastapi import HTTPException

from common_func.pmodels import ClueInsertRequest, ClueListItem, ClueUpdateRequest
from repositories.exceptions import EntityNotFoundError


async def insert_manage_clue(data: ClueInsertRequest) -> dict:
    """向 manage_clue 表插入一条线索记录。"""
    try:
        from repositories.clue_repository import ClueRepository
        new_id = await ClueRepository().insert(data)
        return {"status": "success", "id": new_id}
    except aiomysql.Error as e:
        raise HTTPException(status_code=500, detail=f"数据库插入失败: {str(e)}")


async def query_manage_clue(page: int = 1, page_size: int = 100,
                            owner: Optional[str] = None) -> dict:
    """分页查询线索。"""
    try:
        from repositories.clue_repository import ClueRepository
        total_count, rows = await ClueRepository().query_page(page, page_size, owner)
        total_pages = max(1, (total_count + page_size - 1) // page_size)
        data: list[ClueListItem] = []
        for row in rows:
            data.append(ClueListItem(
                id=row["id"],
                customer_name=row["customer_name"],
                create_time=str(row["create_time"]) if row["create_time"] else "",
                owner=row["owner"],
                source=row["source"],
                lead_level=row.get("lead_level"),
                follow_up_status=row["follow_up_status"],
                company_name=row.get("company_name"),
                country_region=row.get("country_region"),
                product_category=row["product_category"],
                expected_return_public_date=(
                    str(row["expected_return_public_date"])
                    if row.get("expected_return_public_date") else None),
                remark=row.get("remark"),
                email=row.get("email"),
                whatsapp=row.get("whatsapp"),
            ))
        return {
            "status": "success", "page": page, "page_size": page_size,
            "total_count": total_count, "total_pages": total_pages, "data": data,
        }
    except aiomysql.Error as e:
        raise HTTPException(status_code=500, detail=f"数据库查询失败: {str(e)}")


async def update_clue(clue_id: int, data: ClueUpdateRequest) -> dict:
    """更新 manage_clue 中指定 id 的非 None 字段。"""
    try:
        updates: dict = {}
        for field in ("customer_name", "owner", "source", "follow_up_status",
                      "product_category", "lead_level", "company_name",
                      "country_region", "remark", "email", "whatsapp"):
            value = getattr(data, field, None)
            if value is not None:
                updates[field] = value
        if not updates:
            return {"status": "success", "message": "没有需要更新的字段", "updated": False}

        from repositories.clue_repository import ClueRepository
        status = await ClueRepository().update_fields(clue_id, updates)
        if status == "updated":
            return {"status": "success", "message": "更新成功", "updated": True}
        return {"status": "success", "message": "没有字段发生变化", "updated": False}
    except EntityNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except aiomysql.Error as e:
        raise HTTPException(status_code=500, detail=f"数据库更新失败: {str(e)}")
