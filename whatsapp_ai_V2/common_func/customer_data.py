"""Phase 25 · customers 查询/更新数据访问（从 client_data 抽出）。"""
from typing import Optional

import aiomysql
from fastapi import HTTPException

from common_func.client_data_utils import canonical_recipient
from common_func.pmodels import (
    CustomerListItem,
    CustomerUpdateRequest,
    PublicCustomerListItem,
    PublicCustomerUpdateRequest,
)
from repositories.exceptions import EntityNotFoundError


async def query_customers(page: int = 1, page_size: int = 100,
                          state_follow: Optional[int] = None,
                          recipient: Optional[str] = None,
                          search: Optional[str] = None) -> dict:
    try:
        from repositories.customer.customer_repository import CustomerRepository
        if recipient:
            recipient = canonical_recipient(recipient)
        total_count, rows = await CustomerRepository().query_page(
            page, page_size, state_follow, recipient, search)
        total_pages = max(1, (total_count + page_size - 1) // page_size)
        data: list[CustomerListItem] = []
        for row in rows:
            data.append(CustomerListItem(
                id=row["id"],
                phone_number=row["phone_number"],
                recipient=recipient or row.get("recipient"),
                pushname=row.get("pushname"),
                country=row.get("country"),
                company=row.get("company"),
                source=row.get("source"),
                product=row.get("product"),
                email=row.get("email"),
                state_follow=row.get("state_follow", 0),
                follow_lable=row.get("follow_lable"),
                star_rating=str(row["star_rating"]) if row.get("star_rating") is not None else None,
                remarks=row.get("remarks"),
                user_info=row.get("user_info"),
                project_info=row.get("project_info"),
                business_count=row.get("business_count", 0),
                customer_time=str(row["time"]) if row.get("time") else None,
                sales_time=str(row["s.time"]) if row.get("s.time") else None,
            ))
        return {"status": "success", "page": page, "page_size": page_size,
                "total_count": total_count, "total_pages": total_pages,
                "data": data}
    except aiomysql.Error as e:
        raise HTTPException(status_code=500, detail=f"数据库查询失败: {str(e)}")


async def update_customer(customer_id: int, data: CustomerUpdateRequest) -> dict:
    try:
        customer_updates: dict = {}
        sales_updates: dict = {}
        for field in ("pushname", "recipient", "country", "company", "source",
                      "product", "follow_lable", "star_rating", "remarks", "email"):
            value = getattr(data, field, None)
            if value is not None:
                customer_updates[field] = value
        for field in ("user_info", "project_info"):
            value = getattr(data, field, None)
            if value is not None:
                sales_updates[field] = value
        if not customer_updates and not sales_updates:
            return {"status": "success", "message": "没有需要更新的字段", "updated": False}
        from repositories.customer.customer_repository import CustomerRepository
        await CustomerRepository().update_with_sales(
            customer_id, customer_updates, sales_updates)
        return {"status": "success", "message": "更新成功", "updated": True}
    except EntityNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except aiomysql.Error as e:
        raise HTTPException(status_code=500, detail=f"数据库更新失败: {str(e)}")


async def query_public_customers(page: int = 1, page_size: int = 100,
                                 search: Optional[str] = None,
                                 recipient: Optional[str] = None) -> dict:
    try:
        from repositories.customer.customer_repository import CustomerRepository
        total_count, rows = await CustomerRepository().query_public_page(
            page, page_size, search, recipient)
        total_pages = max(1, (total_count + page_size - 1) // page_size)
        data: list[PublicCustomerListItem] = []
        for row in rows:
            data.append(PublicCustomerListItem(
                id=row["id"],
                phone_number=row["phone_number"],
                pushname=row.get("pushname"),
                company=row.get("company"),
                email=row.get("email"),
                remarks=row.get("remarks"),
                business_count=row.get("business_count", 0),
                recipient=row.get("recipient"),
                return_reason=row.get("return_reason"),
                return_time=str(row["return_time"]) if row.get("return_time") else None,
                return_counts=row.get("return_counts"),
            ))
        return {"status": "success", "page": page, "page_size": page_size,
                "total_count": total_count, "total_pages": total_pages,
                "data": data}
    except aiomysql.Error as e:
        raise HTTPException(status_code=500, detail=f"数据库查询失败: {str(e)}")


async def update_public_customer(customer_id: int,
                                 data: PublicCustomerUpdateRequest) -> dict:
    try:
        updates: dict = {}
        for field in ("pushname", "company", "email", "remarks", "return_reason"):
            value = getattr(data, field, None)
            if value is not None:
                updates[field] = value
        if not updates:
            return {"status": "success", "message": "没有需要更新的字段", "updated": False}
        from repositories.customer.customer_repository import CustomerRepository
        status = await CustomerRepository().update_public(customer_id, updates)
        if status == "updated":
            return {"status": "success", "message": "更新成功", "updated": True}
        return {"status": "success", "message": "没有字段发生变化", "updated": False}
    except EntityNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except aiomysql.Error as e:
        raise HTTPException(status_code=500, detail=f"数据库更新失败: {str(e)}")
