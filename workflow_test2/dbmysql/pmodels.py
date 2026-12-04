from pydantic import BaseModel, Field
from typing import Optional

class NewCustomerNotification(BaseModel):
    phone: str
    recipient: str
    conversation_id: str = ""
    time: str = ""

class SetStateRequest(BaseModel):
    phone: str
    state: int  # 目标状态；从公海捞起（customer 在 state=4）时统一落 1=激活客户，由服务端归一
    recipient: Optional[str] = None  # 捞起客户时，需要传入当前销售员的姓名，意味着该客户转为他负责

class NewChatNotification(BaseModel):
    phone: str
    chat: str
    role: str
    recipient: str
    time: str = ""
    msg_id: Optional[str] = ""
    # 发送方稳定身份（我们自己的 action_id / outbox oid）；回显推送也会带上，
    # 前端据此把「即时推送 / 回显 / 历史拉取」三条路径精确合并成同一条。
    client_id: Optional[str] = ""
    # 客户引用回复时带过来的原消息（CRM 里要显示引用条）
    filename: Optional[str] = ""
    sender_name: Optional[str] = ""
    quoted_sender: Optional[str] = ""
    quoted_text: Optional[str] = ""
    # 客户对某条消息的表情（reaction）；非空时走 message_reaction 推送
    reaction: Optional[str] = None

class CustomerStarsUpdate(BaseModel):
    phone: str = Field(..., description="客户电话", max_length=50)
    follow_lable: Optional[str] = Field(None, description="跟进状态选项", max_length=15)
    star_rating: Optional[str] = Field(None, description="客户星级选项", max_length=5)
    remarks: Optional[str] = Field(None, description="备注")
    recipient: str = Field(..., description="业务员姓名", max_length=20)

class UpdateCustomerInfoRequest(BaseModel):
    """前端编辑客户信息表单 — 所有字段均为选填，一次性提交"""
    phone: str = Field(..., description="客户电话（必填，用于定位客户）", max_length=50)
    email: Optional[str] = Field(None, description="邮箱")
    company: Optional[str] = Field(None, description="公司名")
    pushname: Optional[str] = Field(None, description="客户姓名/推送名")
    project_info: Optional[str] = Field(None, description="项目信息")
    country: Optional[str] = Field(None, description="国家地区")


class AutoClaimSettingsRequest(BaseModel):
    """自动捞起设置（Phase 36 v2）：开关 + 每次数量 + 是否自动接激活AI。"""
    recipient: str = Field(..., description="业务员（当前视角账号）", max_length=64)
    enabled: bool = Field(..., description="是否开启自动捞起")
    count: int = Field(5, description="每次捞起数量（1–20）")
    auto_activation: bool = Field(False, description="捞起后是否自动接入激活客户AI")