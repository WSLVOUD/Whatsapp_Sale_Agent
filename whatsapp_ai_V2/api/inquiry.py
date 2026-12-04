from fastapi import APIRouter, Query, Depends, HTTPException, BackgroundTasks
from fastapi.responses import Response
from pathlib import Path
from common_func.pmodels import (
    ClueInsertRequest, ClueListResponse, CustomerListResponse,
    CustomerUpdateRequest, ClueUpdateRequest,
    BusinessInsertRequest, BusinessListResponse, BusinessUpdateRequest,
    PublicCustomerListResponse, PublicCustomerUpdateRequest, LEDProductQuery,
    QuotationCreate
)
from common_func.client_data import (
    insert_manage_clue, query_manage_clue, query_customers,
    update_customer, update_clue,
    insert_business, query_business, update_business, delete_business,
    query_public_customers, update_public_customer, query_mails_by_recipient
)
from common_func.product_data import (
    query_products, count_products, get_filter_options
)
from common_func.lcd_data import (
    query_lcd_products, count_lcd_products, get_lcd_filter_options
)
from common_func.controller_data import (
    query_controller_products, count_controller_products, get_controller_filter_options
)
from common_func.digital_signage_data import (
    query_ds_products, count_ds_products, get_ds_filter_options, get_ds_product_by_type
)
from common_func.led_processor_data import (
    query_lp_products, count_lp_products, get_lp_filter_options, get_lp_product
)
from api.auth import get_current_user, UserInfo
from typing import Optional
import os
from email.header import decode_header
from email import policy
from email.parser import BytesParser
import base64
from fastapi.responses import FileResponse



# ---- 权限辅助 ----

def _is_admin(user: UserInfo) -> bool:
    return user.role == "admin"


inquiry_router = APIRouter(
    prefix="/inquiry",
    tags=["仿询盘云系统接口"],
    responses={404: {"description": "Not found"}},
)


# ==================== 线索管理模块的接口 ====================

@inquiry_router.post("/clue", summary="新增线索记录")
async def create_clue(
    data: ClueInsertRequest,
    current_user: UserInfo = Depends(get_current_user),
):
    """
    新增一条客户线索记录到 manage_clue 表。
    非管理员账号：负责人强制固定为当前登录用户的姓名。
    """
    if not _is_admin(current_user):
        data.owner = current_user.name   # 后端强制覆盖负责人
    result = await insert_manage_clue(data)
    return result


@inquiry_router.put("/clue/{clue_id}", summary="更新线索信息")
async def update_clue_info(
    clue_id: int,
    data: ClueUpdateRequest,
    current_user: UserInfo = Depends(get_current_user),
):
    """
    更新指定线索的可编辑字段。
    非管理员账号：不允许修改负责人字段（后端强制移除）。
    """
    if not _is_admin(current_user):
        data.owner = None  # 非管理员禁止修改负责人
    result = await update_clue(clue_id=clue_id, data=data)
    return result


@inquiry_router.get("/clues", response_model=ClueListResponse, summary="分页查询线索列表")
async def list_clues(
    page: int = Query(1, ge=1, description="页码，从1开始"),
    page_size: int = Query(100, ge=1, le=200, description="每页条数"),
    owner: Optional[str] = Query(None, description="按负责人筛选"),
    current_user: UserInfo = Depends(get_current_user),
):
    """
    分页查询线索列表，按 create_time 降序（最新记录在前）。
    非管理员账号：只能看到负责人为自己的记录。
    """
    if not _is_admin(current_user):
        owner = current_user.name   # 强制只看自己的记录
    result = await query_manage_clue(page=page, page_size=page_size, owner=owner)
    return result


# ==========================客户管理模块的接口==============================


@inquiry_router.get("/customers", response_model=CustomerListResponse, summary="分页查询客户列表")
async def list_customers(
    page: int = Query(1, ge=1, description="页码，从1开始"),
    page_size: int = Query(100, ge=1, le=200, description="每页条数"),
    state_follow: Optional[int] = Query(None, description="按跟进状态筛选 (0=待跟进 1=待激活 2=逼单 3=已成交)"),
    recipient: Optional[str] = Query(None, description="按负责人筛选"),
    search: Optional[str] = Query(None, description="按手机号或客户名模糊搜索"),
    current_user: UserInfo = Depends(get_current_user),
):
    """
    分页查询客户列表，关联 sales 表获取最新沟通信息，按沟通时间降序。
    非管理员账号：只能看到负责人为自己的记录。
    """
    if not _is_admin(current_user):
        recipient = current_user.name   # 强制只看自己的记录
    result = await query_customers(
        page=page,
        page_size=page_size,
        state_follow=state_follow,
        recipient=recipient,
        search=search,
    )
    return result


@inquiry_router.put("/customer/{customer_id}", summary="更新客户信息")
async def update_customer_info(
    customer_id: int,
    data: CustomerUpdateRequest,
    current_user: UserInfo = Depends(get_current_user),
):
    """
    更新指定客户的可编辑字段。
    非管理员账号：不允许修改负责人字段（后端强制移除）。
    """
    if not _is_admin(current_user):
        data.recipient = None  # 非管理员禁止修改负责人
    result = await update_customer(customer_id=customer_id, data=data)
    return result


#======================商机信息模块接口========================


@inquiry_router.post("/business", summary="新增商机记录")
async def create_business(
    data: BusinessInsertRequest,
    current_user: UserInfo = Depends(get_current_user),
):
    """
    新增一条商机记录到 business 表。
    非管理员账号：负责人强制固定为当前登录用户的姓名。
    """
    if not _is_admin(current_user):
        data.recipient = current_user.name   # 后端强制覆盖负责人
    result = await insert_business(data)
    return result


@inquiry_router.get("/businesses", response_model=BusinessListResponse, summary="分页查询商机列表")
async def list_businesses(
    page: int = Query(1, ge=1, description="页码，从1开始"),
    page_size: int = Query(100, ge=1, le=200, description="每页条数"),
    recipient: Optional[str] = Query(None, description="按负责人筛选"),
    state: Optional[str] = Query(None, description="按状态筛选"),
    search: Optional[str] = Query(None, description="按商机名称或客户名模糊搜索"),
    current_user: UserInfo = Depends(get_current_user),
):
    """
    分页查询商机列表，按 create_at 降序。
    非管理员账号：只能看到负责人为自己的记录。
    """
    if not _is_admin(current_user):
        recipient = current_user.name   # 强制只看自己的记录
    result = await query_business(
        page=page,
        page_size=page_size,
        recipient=recipient,
        state=state,
        search=search,
    )
    return result


@inquiry_router.put("/business/{business_id}", summary="更新商机信息")
async def update_business_info(
    business_id: int,
    data: BusinessUpdateRequest,
    current_user: UserInfo = Depends(get_current_user),
):
    """
    更新指定商机的可编辑字段。
    非管理员账号：不允许修改负责人字段（后端强制移除）。
    """
    if not _is_admin(current_user):
        data.recipient = None  # 非管理员禁止修改负责人
    result = await update_business(business_id=business_id, data=data)
    return result


@inquiry_router.delete("/business/{business_id}", summary="删除商机记录")
async def delete_business_info(business_id: int):
    """删除指定商机记录"""
    result = await delete_business(business_id=business_id)
    return result


# ==========================公海客户模块的接口（全开放）==============================


@inquiry_router.get("/public-customers", response_model=PublicCustomerListResponse, summary="分页查询公海客户列表")
async def list_public_customers(
    page: int = Query(1, ge=1, description="页码，从1开始"),
    page_size: int = Query(100, ge=1, le=200, description="每页条数"),
    search: Optional[str] = Query(None, description="按手机号或客户名模糊搜索"),
    recipient: Optional[str] = Query(None, description="按前负责人筛选"),
):
    """
    分页查询公海客户列表（state_follow=4），按退回时间降序。
    公海客户为全开放区域，所有登录用户均可查看全部记录。
    """
    result = await query_public_customers(
        page=page,
        page_size=page_size,
        search=search,
        recipient=recipient,
    )
    return result


@inquiry_router.put("/public-customer/{customer_id}", summary="更新公海客户信息")
async def update_public_customer_info(customer_id: int, data: PublicCustomerUpdateRequest):
    """更新指定公海客户的可编辑字段"""
    result = await update_public_customer(customer_id=customer_id, data=data)
    return result



@inquiry_router.get("/emails_history")
async def get_email_history(customer_email: str):
    """
    根据客户邮箱查询邮件历史记录（我们发出的 + 客户发来的）
    """
    try:
        if not customer_email:
            raise HTTPException(status_code=400, detail="客户邮箱不能为空")

        results = await query_mails_by_recipient(recipient_email=customer_email)

        return {
            "code": 200,
            "message": "查询成功",
            "data": results,
            "total": len(results)
        }

    except HTTPException:
        raise
    except Exception as e:
        print(f"查询邮件历史失败: {e}")
        raise HTTPException(status_code=500, detail=f"查询邮件历史失败: {str(e)}")


@inquiry_router.get("/email_content")
async def get_email_content(file_path: str):
    """
    读取并解析 .eml 文件内容，返回邮件详情 JSON。
    包括：主题、发件人、收件人、日期、正文（text/html）、附件列表。
    """

    try:
        if not file_path:
            raise HTTPException(status_code=400, detail="file_path 不能为空")

        # 安全检查：只允许访问邮件目录（发出的 /data/mails/、收到的 /data/received_mails/）
        real_path = os.path.realpath(file_path)
        if not (real_path.startswith("/data/mails/")
                or real_path.startswith("/data/received_mails/")):
            raise HTTPException(status_code=403, detail="无权访问该路径")

        if not os.path.isfile(real_path):
            raise HTTPException(status_code=404, detail=f"邮件文件不存在: {file_path}")

        with open(real_path, "rb") as f:
            msg = BytesParser(policy=policy.default).parse(f)

        subject = ""
        if msg["subject"]:
            decoded_parts = decode_header(msg["subject"])
            subject = "".join(
                part.decode(charset or "utf-8") if isinstance(part, bytes) else str(part)
                for part, charset in decoded_parts
            )

        sender = msg["from"] or ""
        recipient = msg["to"] or ""
        mail_date = msg["date"] or ""

        # 提取正文 + 收集内嵌图片（cid → data URI）


        body_text = ""
        body_html = ""
        inline_images: dict[str, str] = {}  # cid → data URI

        if msg.is_multipart():
            for part in msg.walk():
                ct = part.get_content_type()
                # 正文
                if ct == "text/plain" and not body_text:
                    try:
                        body_text = part.get_content()
                    except Exception:
                        body_text = ""
                elif ct == "text/html" and not body_html:
                    try:
                        body_html = part.get_content()
                    except Exception:
                        body_html = ""
                # 内嵌图片（inline，有 Content-ID 的 image/*）
                content_id = str(part.get("Content-ID", "")).strip("<>")
                if content_id and ct.startswith("image/"):
                    payload = part.get_payload(decode=True)
                    if payload:
                        b64 = base64.b64encode(payload).decode("ascii")
                        inline_images[content_id] = f"data:{ct};base64,{b64}"
        else:
            ct = msg.get_content_type()
            try:
                if ct == "text/html":
                    body_html = msg.get_content()
                else:
                    body_text = msg.get_content()
            except Exception:
                body_text = ""

        # 将 HTML 中的 cid:xxx 引用替换为 data URI
        if body_html and inline_images:
            for cid, data_uri in inline_images.items():
                body_html = body_html.replace(f"cid:{cid}", data_uri)

        # 附件列表（仅 disposition=attachment，不含 inline），索引从 0 顺序编号
        attachments: list[dict] = []
        attach_idx = 0
        for part in msg.walk():
            disposition = str(part.get("Content-Disposition", ""))
            if "attachment" in disposition:
                filename = part.get_filename() or f"attachment_{attach_idx}"
                # 解码文件名
                decoded_name_parts = decode_header(filename)
                filename_decoded = "".join(
                    p.decode(c or "utf-8") if isinstance(p, bytes) else str(p)
                    for p, c in decoded_name_parts
                )
                attachments.append({
                    "index": attach_idx,
                    "filename": filename_decoded,
                    "content_type": part.get_content_type(),
                    "size": len(part.get_payload(decode=True) or b""),
                })
                attach_idx += 1

        return {
            "code": 200,
            "data": {
                "subject": subject,
                "from": sender,
                "to": recipient,
                "date": mail_date,
                "body_text": body_text,
                "body_html": body_html,
                "attachments": attachments,
            },
        }

    except HTTPException:
        raise
    except Exception as e:
        print(f"解析邮件失败: {e}")
        raise HTTPException(status_code=500, detail=f"解析邮件失败: {str(e)}")


@inquiry_router.get("/email_attachment")
async def get_email_attachment(file_path: str, index: int = 0):
    """
    下载 .eml 邮件中的附件。
    """


    try:
        if not file_path:
            raise HTTPException(status_code=400, detail="file_path 不能为空")

        real_path = os.path.realpath(file_path)
        if not (real_path.startswith("/data/mails/")
                or real_path.startswith("/data/received_mails/")):
            raise HTTPException(status_code=403, detail="无权访问该路径")

        if not os.path.isfile(real_path):
            raise HTTPException(status_code=404, detail="邮件文件不存在")

        with open(real_path, "rb") as f:
            msg = BytesParser(policy=policy.default).parse(f)

        # 遍历附件，按 0-based index 匹配
        attachment_idx = 0
        for part in msg.walk():
            disposition = str(part.get("Content-Disposition", ""))
            if "attachment" in disposition:
                if attachment_idx == index:
                    payload = part.get_payload(decode=True)
                    if payload is None:
                        raise HTTPException(status_code=500, detail="附件内容为空")
                    filename = part.get_filename() or f"attachment_{index}"
                    try:
                        decoded_name_parts = decode_header(filename)
                        filename_decoded = "".join(
                            p.decode(c or "utf-8") if isinstance(p, bytes) else str(p)
                            for p, c in decoded_name_parts
                        )
                    except Exception:
                        filename_decoded = filename

                    # RFC 5987 编码文件名（支持中文等 Unicode 字符）
                    from urllib.parse import quote
                    safe_filename = quote(filename_decoded, safe='')
                    return Response(
                        content=payload,
                        media_type=part.get_content_type() or "application/octet-stream",
                        headers={
                            "Content-Disposition": f"attachment; filename*=UTF-8''{safe_filename}",
                            "Content-Length": str(len(payload)),
                        },
                    )
                attachment_idx += 1

        raise HTTPException(status_code=404, detail=f"附件 index={index} 不存在")

    except HTTPException:
        raise
    except Exception as e:
        print(f"[attachment] error={type(e).__name__}")
        raise HTTPException(status_code=500, detail=f"获取附件失败: {str(e)}")
    
#======================产品管理模块之LED产品========================
@inquiry_router.post("/led_products")
async def get_led_products(query: LEDProductQuery):
    """
    获取LED产品列表
    支持按performance、in_out、type三个维度灵活筛选
    """
    try:
        # 计算偏移量
        offset = (query.page - 1) * query.page_size
        
        # 查询产品列表
        products = await query_products(
            performance=query.performance,
            in_out=query.in_out,
            type=query.type,
            limit=query.page_size,
            offset=offset

        )
        
        # 统计总数
        total = await count_products(
            performance=query.performance,
            in_out=query.in_out,
            type=query.type
        )
        
        # 计算总页数
        total_pages = (total + query.page_size - 1) // query.page_size if total > 0 else 0
        
        return {
            "code": 200,
            "message": "success",
            "data": {
                "list": products,
                "pagination": {
                    "page": query.page,
                    "page_size": query.page_size,
                    "total": total,
                    "total_pages": total_pages,
                    "has_next": query.page < total_pages,
                    "has_prev": query.page > 1
                },
                "filters": {
                    "performance": query.performance,
                    "in_out": query.in_out,
                    "type": query.type
                }
            },
        }
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"获取产品列表失败: {str(e)}"
        )


@inquiry_router.get("/led_products/filters")
async def get_led_filter_options():
    """
    获取所有可用的筛选选项
    用于前端渲染下拉菜单
    """
    try:
        options = await get_filter_options()
        
        return {
            "code": 200,
            "message": "success",
            "data": options,
        }
        
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"获取筛选选项失败: {str(e)}"
        )


@inquiry_router.get("/led_products/{model}")
async def get_led_product_detail(model: str):
    """
    获取单个LED产品详情
    """
    try:
        # 查询单个产品
        products = await query_products(
            performance=None,
            in_out=None,
            type=None,
            limit=1,
            offset=0,
            model=model  # 需要修改query_products函数支持按model查询
        )
        
        if not products:
            raise HTTPException(
                status_code=404,
                detail=f"产品 {model} 不存在"
            )
        
        return {
            "code": 200,
            "message": "success",
            "data": products[0],
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"获取产品详情失败: {str(e)}"
        )


# ==================== 报价管理模块 ====================

from common_func.quotation import QuotationService
from pydantic import BaseModel, Field


class LEDCalculateRequest(BaseModel):
    """LED 计算请求体"""
    model: str = Field(..., description="产品型号")
    length: float = Field(..., ge=0.1, description="客户要求的长度（米）")
    height: float = Field(..., ge=0.1, description="客户要求的高度（米）")


@inquiry_router.post("/led_calculate")
async def led_calculate(req: LEDCalculateRequest):
    """
    LED 显示屏计算器
    根据产品型号 + 客户需求尺寸，计算箱体数量和总价格
    """
    try:
        led_output = await QuotationService._calculate_led_for_quotation(
            model=req.model,
            length=req.length,
            height=req.height,
        )
        if led_output is None:
            raise HTTPException(status_code=404, detail=f"产品 {req.model} 不存在")

        return {
            "code": 200,
            "message": "success",
            "data": led_output.model_dump(),
        }

    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"LED计算失败: {str(e)}",
        )


@inquiry_router.post("/quotation/create")
async def create_quotation(
    data: QuotationCreate,
    current_user=Depends(get_current_user),
):
    """
    创建报价单
    生成 Excel 报价文件 + 写入 MySQL quotation 表
    """
    try:
        # 自动用当前登录用户信息填充 sales_info 缺失字段
        if not data.sales_info.name:
            data.sales_info.name = current_user.name or current_user.username
        if not data.sales_info.email:
            data.sales_info.email = current_user.email or current_user.username
        if not data.sales_info.phone:
            data.sales_info.phone = current_user.whatsapp or ""

        result = await QuotationService.create_quotation_with_excel(data)

        return {
            "code": 200,
            "message": "报价单创建成功",
            "data": result,
        }

    except FileNotFoundError as e:
        raise HTTPException(status_code=500, detail=str(e))
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"创建报价单失败: {str(e)}",
        )


@inquiry_router.get("/quotation/{quotation_id}")
async def get_quotation(quotation_id: int):
    """获取报价单详情"""
    try:
        row = await QuotationService.get_quotation_by_id(quotation_id)
        if row is None:
            raise HTTPException(status_code=404, detail="报价单不存在")

        return {
            "code": 200,
            "message": "success",
            "data": row,
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"获取报价单失败: {str(e)}",
        )


@inquiry_router.get("/quotation/download/{filename}")
async def download_quotation_excel(filename: str, background_tasks: BackgroundTasks):
    """
    下载报价单 Excel 文件，下载完成后自动删除服务器端文件
    """

    filepath = QuotationService.EXPORT_DIR / filename
    if not filepath.exists():
        raise HTTPException(status_code=404, detail="文件不存在")

    # 下载完成后在后台删除临时文件
    background_tasks.add_task(lambda: filepath.unlink(missing_ok=True))

    return FileResponse(
        path=str(filepath),
        filename=filename,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


# ==================== LCD 产品模块 ====================

class LCDProductQuery(BaseModel):
    """LCD 产品查询参数"""
    category: Optional[str] = Field(None, description="产品大类: screen / bracket / others")
    type: Optional[str] = Field(None, description="产品小类")
    page: int = Field(1, ge=1, description="页码")
    page_size: int = Field(12, ge=1, le=100, description="每页数量")


@inquiry_router.get("/lcd_products/filters")
async def get_lcd_filter_options_endpoint():
    """获取 LCD 产品筛选选项"""
    try:
        options = await get_lcd_filter_options()
        return {"code": 200, "message": "success", "data": options}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取筛选选项失败: {str(e)}")


@inquiry_router.get("/lcd_products")
async def get_lcd_products(
    category: Optional[str] = Query(None, description="产品大类"),
    type: Optional[str] = Query(None, description="产品小类"),
    page: int = Query(1, ge=1),
    page_size: int = Query(12, ge=1, le=100),
):
    """获取 LCD 产品列表，支持按 category / type 筛选"""
    try:
        offset = (page - 1) * page_size
        products = await query_lcd_products(
            category=category,
            lcd_type=type,
            limit=page_size,
            offset=offset,
        )
        total = await count_lcd_products(category=category, lcd_type=type)
        total_pages = (total + page_size - 1) // page_size if total > 0 else 0

        return {
            "code": 200,
            "message": "success",
            "data": {
                "list": products,
                "pagination": {
                    "page": page,
                    "page_size": page_size,
                    "total": total,
                    "total_pages": total_pages,
                    "has_next": page < total_pages,
                    "has_prev": page > 1,
                },
                "filters": {"category": category, "type": type},
            },
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取LCD产品列表失败: {str(e)}")


@inquiry_router.get("/lcd_products/{model:path}")
async def get_lcd_product_detail(model: str):
    """获取单个 LCD 产品详情（按 Model 精确匹配）"""
    try:
        products = await query_lcd_products(model=model, limit=1, offset=0)
        if not products:
            raise HTTPException(status_code=404, detail=f"产品 {model} 不存在")
        return {"code": 200, "message": "success", "data": products[0]}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取LCD产品详情失败: {str(e)}")


@inquiry_router.post("/lcd_picture")
async def serve_lcd_picture(body: dict):
    """提供 LCD 产品图片（POST JSON: {"path": "/home/ubuntu/..."}）"""
    import os as _os

    path = body.get("path", "") if isinstance(body, dict) else ""
    if not path:
        raise HTTPException(status_code=400, detail="缺少 path 参数")
    if not _os.path.isfile(path):
        raise HTTPException(status_code=404, detail=f"图片文件不存在: {path}")
    try:
        return FileResponse(path=path)
    except Exception as e:
        print(f"[attachment] error={type(e).__name__}")
        raise HTTPException(status_code=500, detail=f"读取图片失败: {str(e)}")


# ==================== 控制器产品模块 ====================


@inquiry_router.get("/controller_products/filters")
async def get_controller_filter_options_endpoint():
    """获取控制器产品筛选选项"""
    try:
        options = await get_controller_filter_options()
        return {"code": 200, "message": "success", "data": options}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取筛选选项失败: {str(e)}")


@inquiry_router.get("/controller_products")
async def get_controller_products(
    type: Optional[str] = Query(None, description="产品类型"),
    page: int = Query(1, ge=1),
    page_size: int = Query(12, ge=1, le=100),
):
    """获取控制器产品列表，支持按 type 筛选"""
    try:
        offset = (page - 1) * page_size
        products = await query_controller_products(
            ctrl_type=type, limit=page_size, offset=offset
        )
        total = await count_controller_products(ctrl_type=type)
        total_pages = (total + page_size - 1) // page_size if total > 0 else 0
        return {
            "code": 200, "message": "success",
            "data": {
                "list": products,
                "pagination": {
                    "page": page, "page_size": page_size, "total": total,
                    "total_pages": total_pages,
                    "has_next": page < total_pages, "has_prev": page > 1,
                },
                "filters": {"type": type},
            },
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取控制器产品列表失败: {str(e)}")


@inquiry_router.get("/controller_products/{model:path}")
async def get_controller_product_detail(model: str):
    """获取单个控制器产品详情（按 Model 精确匹配）"""
    try:
        products = await query_controller_products(model=model, limit=1, offset=0)
        if not products:
            raise HTTPException(status_code=404, detail=f"产品 {model} 不存在")
        return {"code": 200, "message": "success", "data": products[0]}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取控制器产品详情失败: {str(e)}")


# ==================== 数字标牌产品模块 ====================


@inquiry_router.get("/digital_signage_products/filters")
async def get_ds_filter_options_endpoint():
    """获取数字标牌产品筛选选项"""
    try:
        options = await get_ds_filter_options()
        return {"code": 200, "message": "success", "data": options}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取筛选选项失败: {str(e)}")


@inquiry_router.get("/digital_signage_products")
async def get_ds_products(
    type: Optional[str] = Query(None, description="产品类型"),
    page: int = Query(1, ge=1),
    page_size: int = Query(12, ge=1, le=100),
):
    """获取数字标牌产品列表，按 Type 去重"""
    try:
        offset = (page - 1) * page_size
        products = await query_ds_products(ds_type=type, limit=page_size, offset=offset)
        total = await count_ds_products(ds_type=type)
        total_pages = (total + page_size - 1) // page_size if total > 0 else 0
        return {
            "code": 200, "message": "success",
            "data": {
                "list": products,
                "pagination": {
                    "page": page, "page_size": page_size, "total": total,
                    "total_pages": total_pages,
                    "has_next": page < total_pages, "has_prev": page > 1,
                },
                "filters": {"type": type},
            },
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取产品列表失败: {str(e)}")


@inquiry_router.get("/digital_signage_products/detail")
async def get_ds_product_detail(ds_type: str = Query(..., description="产品 Type")):
    """获取单个数字标牌产品详情（含全部 Specs）"""
    try:
        product = await get_ds_product_by_type(type_name=ds_type)
        if not product:
            raise HTTPException(status_code=404, detail=f"产品 {ds_type} 不存在")
        return {"code": 200, "message": "success", "data": product}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取产品详情失败: {str(e)}")


# ==================== 通用图片服务（支持相对路径） ====================

_PROJECT_ROOT = Path(__file__).parent.parent


@inquiry_router.post("/serve_image")
async def serve_image(body: dict):
    """
    提供产品图片，支持绝对路径和相对路径
    POST JSON: {"path": "/absolute/img.png"} 或 {"path": "./imgs/img.png"}
    """
    import os as _os

    path = body.get("path", "") if isinstance(body, dict) else ""
    if not path:
        raise HTTPException(status_code=400, detail="缺少 path 参数")

    if path.startswith("./") or path.startswith("../") or not path.startswith("/"):
        filepath = _PROJECT_ROOT / path.lstrip("./")
    else:
        filepath = Path(path)
    filepath = filepath.resolve()

    if not _os.path.isfile(str(filepath)):
        raise HTTPException(status_code=404, detail=f"图片文件不存在: {filepath}")

    try:
        return FileResponse(path=str(filepath))
    except Exception as e:
        print(f"[attachment] error={type(e).__name__}")
        raise HTTPException(status_code=500, detail=f"读取图片失败: {str(e)}")


# ==================== LED处理器产品模块 ====================


@inquiry_router.get("/led_processor_products/filters")
async def get_lp_filter_options_endpoint():
    try:
        options = await get_lp_filter_options()
        return {"code": 200, "message": "success", "data": options}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取筛选选项失败: {str(e)}")


@inquiry_router.get("/led_processor_products")
async def get_lp_products(
    type: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(12, ge=1, le=100),
):
    try:
        offset = (page - 1) * page_size
        products = await query_lp_products(lp_type=type, limit=page_size, offset=offset)
        total = await count_lp_products(lp_type=type)
        total_pages = (total + page_size - 1) // page_size if total > 0 else 0
        return {
            "code": 200, "message": "success",
            "data": {
                "list": products,
                "pagination": {"page": page, "page_size": page_size, "total": total, "total_pages": total_pages, "has_next": page < total_pages, "has_prev": page > 1},
                "filters": {"type": type},
            },
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取产品列表失败: {str(e)}")


@inquiry_router.get("/led_processor_products/detail")
async def get_lp_product_detail(
    lp_type: str = Query(..., description="产品 Type"),
    item: str = Query(..., description="产品 Item"),
):
    try:
        print(f"[LP Detail] Requested: type={lp_type}, item={item}")
        product = await get_lp_product(type_name=lp_type, item_name=item)
        if not product:
            raise HTTPException(status_code=404, detail=f"产品 {lp_type} / {item} 不存在")
        return {"code": 200, "message": "success", "data": product}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取产品详情失败: {str(e)}")
    

