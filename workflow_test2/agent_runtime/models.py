"""Runtime 请求模型。"""
from pydantic import BaseModel


class RegenerateRequest(BaseModel):
    chat_id: str
    old_img_link: str
    new_prompt: str

