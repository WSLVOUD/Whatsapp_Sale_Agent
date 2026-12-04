from pydantic import BaseModel

# 定义请求体模型
class UserInfoRequest(BaseModel):
    phone: str
    user_info: str

#@app.post('/user_info')
async def insert_conversation(request: UserInfoRequest):    
#body {
#   "phone": "13800138000",
#   "user_info": "你的用户信息内容"
# }
    return {"code": 200, "msg": "success", "data": {"phone": request.phone}}