from pydantic import BaseModel, Field
from typing import Optional, List
from decimal import Decimal
from datetime import datetime
# ==================== Pydantic 模型 ====================

class ClueInsertRequest(BaseModel):
    """
    插入线索记录请求体
    - id: 自动递增，不传
    - create_time: 自动填充 CURRENT_TIMESTAMP，不传
    - expected_return_public_date: 由数据库自动计算（create_time + 15天），不传
    - 其他所有字段均为必填项
    """
    customer_name: str = Field(..., max_length=15, description="客户姓名")
    owner: str = Field(..., max_length=10, description="负责人")
    source: str = Field(..., max_length=15, description="线索来源")
    follow_up_status: str = Field(..., max_length=15, description="跟进状态")
    product_category: str = Field(..., max_length=10, description="需求产品大类")
    lead_level: str = Field(..., max_length=20, description="线索等级")
    company_name: str = Field(..., max_length=30, description="公司名称")
    country_region: str = Field(..., max_length=20, description="国家地区")
    remark: str = Field(..., description="需求备注")
    email: str = Field(..., max_length=20, description="邮箱")
    whatsapp: str = Field(..., max_length=25, description="Whatsapp")


class ClueListItem(BaseModel):
    """查询返回的单条线索记录（按前端表格列顺序）"""
    id: int
    customer_name: str
    create_time: str          # datetime 序列化为字符串
    owner: str
    source: str
    lead_level: Optional[str] = None
    follow_up_status: str
    company_name: Optional[str] = None
    country_region: Optional[str] = None
    product_category: str
    expected_return_public_date: Optional[str] = None
    remark: Optional[str] = None
    email: Optional[str] = None
    whatsapp: Optional[str] = None


class ClueListResponse(BaseModel):
    """分页查询响应"""
    status: str
    page: int
    page_size: int
    total_count: int
    total_pages: int
    data: list[ClueListItem]


class ClueUpdateRequest(BaseModel):
    """更新线索信息请求体 —— 所有字段可选，只传需要更新的字段"""
    customer_name: Optional[str] = Field(None, max_length=15, description="客户姓名")
    owner: Optional[str] = Field(None, max_length=10, description="负责人")
    source: Optional[str] = Field(None, max_length=15, description="线索来源")
    follow_up_status: Optional[str] = Field(None, max_length=15, description="跟进状态")
    product_category: Optional[str] = Field(None, max_length=10, description="需求产品大类")
    lead_level: Optional[str] = Field(None, max_length=20, description="线索等级")
    company_name: Optional[str] = Field(None, max_length=30, description="公司名称")
    country_region: Optional[str] = Field(None, max_length=20, description="国家地区")
    remark: Optional[str] = Field(None, description="需求备注")
    email: Optional[str] = Field(None, max_length=20, description="邮箱")
    whatsapp: Optional[str] = Field(None, max_length=25, description="Whatsapp")


# ==================== 客户管理模块模型 ====================

class CustomerListItem(BaseModel):
    """查询返回的单条客户记录（字段与原 customers_tables 查询一致）"""
    id: int
    phone_number: str
    recipient: Optional[str] = None
    pushname: Optional[str] = None
    country: Optional[str] = None
    company: Optional[str] = None
    source: Optional[str] = None
    product: Optional[str] = None
    email: Optional[str] = None
    state_follow: int = 0
    follow_lable: Optional[str] = None
    star_rating: Optional[str] = None
    remarks: Optional[str] = None
    user_info: Optional[str] = None
    project_info: Optional[str] = None
    business_count: int = 0  # 关联 business 表中 pushname 匹配的记录数
    # c.time / s.time 去歧义——原查询返回两个 time 列
    customer_time: Optional[str] = Field(None, validation_alias='time')
    sales_time: Optional[str] = Field(None, validation_alias='s.time')

    model_config = {'populate_by_name': True}


class CustomerListResponse(BaseModel):
    """客户分页查询响应"""
    status: str
    page: int
    page_size: int
    total_count: int
    total_pages: int
    data: list[CustomerListItem]


class CustomerUpdateRequest(BaseModel):
    """更新客户信息请求体 —— 所有字段可选，只传需要更新的字段"""
    pushname: Optional[str] = Field(None, max_length=100, description="客户姓名")
    recipient: Optional[str] = Field(None, max_length=50, description="负责人")
    country: Optional[str] = Field(None, max_length=50, description="国家")
    company: Optional[str] = Field(None, max_length=100, description="公司名称")
    email: Optional[str] = Field(None, max_length=80, description="客户邮箱")
    source: Optional[str] = Field(None, max_length=50, description="询盘来源")
    product: Optional[str] = Field(None, max_length=50, description="产品类型")
    follow_lable: Optional[str] = Field(None, max_length=50, description="跟进状态标签")
    star_rating: Optional[str] = Field(None, max_length=10, description="客户星级")
    remarks: Optional[str] = Field(None, description="备注")
    user_info: Optional[str] = Field(None, description="客户信息 / sales 表")
    project_info: Optional[str] = Field(None, description="项目信息 / sales 表")


# ==================== 商机信息模块模型 ====================

class BusinessInsertRequest(BaseModel):
    """新增商机请求体"""
    order_name: str = Field(..., max_length=120, description="商机名称")
    company: Optional[str] = Field(None, max_length=100, description="公司名称")
    pushname: str = Field(..., max_length=40, description="客户名称")
    type_label: Optional[str] = Field(None, max_length=15, description="商机类型：询盘商机/技术支持订单")
    recipient: str = Field(..., max_length=15, description="负责人姓名")
    state: Optional[str] = Field("进行中", max_length=8, description="状态：进行中/赢单/输单")
    stage: Optional[str] = Field(None, max_length=8, description="销售阶段：需求确认/发送报价/客户反馈/成交")
    win_rate: Optional[int] = Field(None, description="赢率")
    expected_amount: Optional[float] = Field(None, description="预计销售金额")
    deal_amount: Optional[float] = Field(None, description="成交金额")
    remarks: Optional[str] = Field(None, description="商机备注")


class BusinessListItem(BaseModel):
    """查询返回的单条商机记录"""
    id: int
    order_name: str
    company: Optional[str] = None
    pushname: str
    type_label: Optional[str] = None
    create_at: str
    recipient: str
    state: Optional[str] = None
    stage: Optional[str] = None
    win_rate: Optional[int] = None
    expected_amount: Optional[float] = None
    deal_amount: Optional[float] = None
    remarks: Optional[str] = None


class BusinessListResponse(BaseModel):
    """商机分页查询响应"""
    status: str
    page: int
    page_size: int
    total_count: int
    total_pages: int
    data: list[BusinessListItem]


class BusinessUpdateRequest(BaseModel):
    """更新商机请求体 —— 所有字段可选"""
    order_name: Optional[str] = Field(None, max_length=120, description="商机名称")
    company: Optional[str] = Field(None, max_length=100, description="公司名称")
    pushname: Optional[str] = Field(None, max_length=40, description="客户名称")
    type_label: Optional[str] = Field(None, max_length=15, description="商机类型")
    recipient: Optional[str] = Field(None, max_length=15, description="负责人姓名")
    state: Optional[str] = Field(None, max_length=8, description="状态")
    stage: Optional[str] = Field(None, max_length=8, description="销售阶段")
    win_rate: Optional[int] = Field(None, description="赢率")
    expected_amount: Optional[float] = Field(None, description="预计销售金额")
    deal_amount: Optional[float] = Field(None, description="成交金额")
    remarks: Optional[str] = Field(None, description="商机备注")


# ==================== 公海客户模块模型 ====================


class PublicCustomerListItem(BaseModel):
    """查询返回的单条公海客户记录"""
    id: int
    phone_number: str
    pushname: Optional[str] = None
    company: Optional[str] = None
    email: Optional[str] = None
    remarks: Optional[str] = None
    business_count: int = 0
    recipient: Optional[str] = None          # 前负责人
    return_reason: Optional[str] = None       # 退回原因
    return_time: Optional[str] = None         # 退回时间
    return_counts: Optional[int] = None       # 退回次数


class PublicCustomerListResponse(BaseModel):
    """公海客户分页查询响应"""
    status: str
    page: int
    page_size: int
    total_count: int
    total_pages: int
    data: list[PublicCustomerListItem]


class PublicCustomerUpdateRequest(BaseModel):
    """更新公海客户信息请求体 —— 所有字段可选"""
    pushname: Optional[str] = Field(None, max_length=100, description="客户姓名")
    company: Optional[str] = Field(None, max_length=100, description="公司名称")
    email: Optional[str] = Field(None, max_length=80, description="客户邮箱")
    remarks: Optional[str] = Field(None, description="备注")
    return_reason: Optional[str] = Field(None, description="退回原因")


class LEDProductQuery(BaseModel):
    performance: Optional[str] = Field(None, description="性能等级 (TW11/TW21/TW31)")
    in_out: Optional[str] = Field(None, description="室内外 (indoor/outdoor)")
    type: Optional[str] = Field(None, description="类型 (fixed/rental)")
    page: int = Field(1, ge=1, description="页码，从1开始")
    page_size: int = Field(20, ge=1, le=100, description="每页数量，最大100")


#报价请求体
class CustomerQuota(BaseModel):
    name: str
    phone: str
    email: str
    company: Optional[str] = None

class SalesQuota(BaseModel):
    name: str
    phone: str
    email: str


#只传入关键计算价格的字段
class LEDInput(BaseModel):

    length: float = Field(..., description="长度（米）", ge=0)
    height: float = Field(..., description="宽度（米）", ge=0)
    square_price: Decimal = Field(ge=0)  #模组单价（USD/平方米）
    cabinets_size: str

#输出计算结果，以及产品参数，用于写在报价模板.xlsx
class LEDOutput(BaseModel):

    model: str
    qty: int = Field(gt=0)   #模组数量（产品数量）
    square_price: Decimal = Field(ge=0)  #模组单价（USD/平方米）
    subtotal: Decimal = Field(ge=0)
    args: dict = Field(..., description="产品参数(pixel_pitch，cabinets_size，led_size(把LEDInput的长宽整理格式为：3m*2m)也写在这里),用于写在报价模板.xlsx")



class LCDProduct(BaseModel):

    model: str
    qty: int = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    subtotal: Decimal = Field(ge=0)
    spec: Optional[str] = None
    lcd_type: Optional[str] = None   # 产品小类，用于 Excel 列B
    category: Optional[str] = None   # 产品大类

class ControllerProduct(BaseModel):

    model: str
    qty: int = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    subtotal: Decimal = Field(ge=0)
    spec: Optional[str] = None
    # 控制器特有字段
    control_points: Optional[str] = None
    input_ports: Optional[str] = None

class QuotationCreate(BaseModel):
    customer_info: CustomerQuota
    sales_info: SalesQuota
    leds: Optional[List[LEDOutput]] = []
    lcds: Optional[List[LCDProduct]] = []
    controllers: Optional[List[ControllerProduct]] = []
    remark: Optional[str] = None

class QuotationResponse(BaseModel):
    id: int
    quotation_no: str
    customer_info: CustomerQuota
    sales_info: SalesQuota
    leds: Optional[List[LEDOutput]] = []
    lcds: Optional[List[LCDProduct]] = []
    controllers: Optional[List[ControllerProduct]] = []
    total_amount: Decimal
    created_at: datetime
    
    class Config:
        from_attributes = True

#===========