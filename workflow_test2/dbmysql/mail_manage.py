
import requests
from urllib.parse import quote
from dbmysql.caozuo import get_client_by_phone, get_recipient_by_email, update_client_images_by_phone, update_email_images_by_phone, insert_email_record
import os
from dotenv import load_dotenv
import time
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.header import Header
import time
import base64
import asyncio
from config.settings import load_settings

api_key = load_settings().research.ark_api_key


# webhook URL
def call_webhook():
    url = f'{load_settings().n8n.base_url}/webhook/email'

    # 发送 GET 请求
    try:
        response = requests.get(url, timeout=(10, 60))
        
        # 检查响应状态
        if response.status_code == 200:
            print("✅ Webhook 触发成功！")
            print(f"响应内容: {response.text}")
        else:
            print(f"❌ 触发失败，状态码: {response.status_code}")
            print(f"响应内容: {response.text}")
            
    except requests.exceptions.RequestException as e:
        print(f"❌ 请求失败: {e}")


def call_quota():
    url = f'{load_settings().n8n.base_url}/webhook/quota'

    # 发送 GET 请求
    try:
        response = requests.get(url, timeout=(10, 60))
        
        # 检查响应状态
        if response.status_code == 200:
            print("✅ Webhook 触发成功！")
            print(f"响应内容: {response.text}")
        else:
            print(f"❌ 触发失败，状态码: {response.status_code}")
            print(f"响应内容: {response.text}")
            
    except requests.exceptions.RequestException as e:
        print(f"❌ 请求失败: {e}")



# 配置信息
SENDER_EMAIL = os.environ["WORKFLOW_MAIL_SENDER_EMAIL"]
SENDER_PASSWORD = os.environ["WORKFLOW_MAIL_SENDER_PASSWORD"]

async def send_approval_email(project_info: str, img_link: str, ChatID: str, img_path: str):
    """
    发送审核邮件给业务员，带确认按钮和重新生成按钮
    regenerate_context: 包含重新生成所需的上下文信息
    """
    # 读取本地图片并转为base64
    with open(img_path, 'rb') as f:
        img_data = f.read()
        img_base64 = base64.b64encode(img_data).decode('utf-8')
    

    img_src = f"data:image/jpeg;base64,{img_base64}"


    SERVER_BASE_URL = load_settings().crm.follower_base_url
    
    # 生成确认链接
    confirm_url = f"{SERVER_BASE_URL}/agents/send_image?chat_id={ChatID}&img_link={img_link}"
    
    # 生成重新生成页面的链接（带参数）
    regenerate_url = f"{SERVER_BASE_URL}/agents/regenerate_page?chat_id={ChatID}&old_img_link={img_link}&project_info={quote(project_info)}"
    
    # HTML邮件正文，包含两个按钮
    html_content = f"""
    <html>
    <head>
        <meta charset="UTF-8">
        <style>
            body {{ font-family: Arial, sans-serif; }}
            .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
            .info {{ background: #f0f0f0; padding: 10px; margin: 10px 0; }}
            img {{ max-width: 100%; height: auto; margin: 10px 0; }}
            .btn {{
                display: inline-block;
                padding: 10px 20px;
                margin: 10px 5px;
                text-decoration: none;
                border-radius: 5px;
                cursor: pointer;
                border: none;
                font-size: 16px;
            }}
            .btn-confirm {{
                background: #4CAF50;
                color: white;
            }}
            .btn-regenerate {{
                background: #FF9800;
                color: white;
            }}
            .input-group {{
                margin: 10px 0;
                padding: 10px;
                background: #fff3e0;
                border-radius: 5px;
            }}
            .prompt-input {{
                width: 100%;
                padding: 8px;
                margin: 5px 0;
                border: 1px solid #ddd;
                border-radius: 4px;
                box-sizing: border-box;
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <h2>图片发送审核</h2>
            <div class="info">
                <strong>客户电话：</strong> {ChatID}<br>
                <strong>项目信息：</strong> {project_info}
            </div>
            <img src="{img_src}" alt="生成的图片" style="max-width:100%">
            <br>
            <a href="{confirm_url}" class="btn btn-confirm" style="color:white;">✓ 确认发送给客户</a>
            <a href="{regenerate_url}" class="btn btn-regenerate" style="color:white;">⟳ 再次生成图片</a>
            <p style="font-size:12px; color:#999;">点击"确认发送"直接发送图片给客户<br>点击"再次生成图片"可输入新提示词重新生成</p>
        </div>
    </body>
    </html>
    """
    sales = await get_recipient_by_email(phone_number=ChatID)
    if sales:
        sales_name = sales.get('recipient')
        sales_email = f'{sales_name}@isemc.com'
    else:

        #同步请求接口
        # Phase 21：6001 地址可由 CRM_BASE_URL 覆盖（测试 6103 指向测试 6101），
        # 默认值保持生产历史行为不变。
        _crm_base = (load_settings().crm.base_url or "http://127.0.0.1:6001").rstrip("/")
        url = f'{_crm_base}/ds/api/assign'
        headers = {'accept': 'application/json'}
        response = requests.get(url, headers=headers, timeout=(10, 60))
        data = response.json()
        insert_name = data.get('email').split('@')[0]
        if await insert_email_record(ChatID, insert_name):
            sales = await get_recipient_by_email(phone_number=ChatID)
            sales_name = sales.get('recipient')
            sales_email = f'{sales_name}@isemc.com'


    # 创建邮件
    msg = MIMEMultipart('related')
    msg['From'] = Header(SENDER_EMAIL, 'utf-8')
    msg['To'] = Header(sales_email, 'utf-8')
    msg['Subject'] = Header(f'待审核图片-客户{ChatID}', 'utf-8')
    #print(f'成功向{sales_email}发送生成图片邮件')
    
    # 添加HTML正文
    msg.attach(MIMEText(html_content, 'html', 'utf-8'))
    
    # 发送邮件
    smtp_server = "smtp.exmail.qq.com"
    smtp_port = 465
    server = smtplib.SMTP_SSL(smtp_server, smtp_port)
    server.login(SENDER_EMAIL, SENDER_PASSWORD)
    server.sendmail(SENDER_EMAIL, [sales_email], msg.as_string())
    server.quit()
    await update_client_images_by_phone(phone=ChatID)
    await update_email_images_by_phone(image_path=img_link, phone=ChatID)



async def text2img_with_context(prompt: str, ChatID: str):
    """带上下文的文生图函数"""
    url = "https://ark.cn-beijing.volces.com/api/v3/images/generations"
    
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}"
    }
    
    data = {
        "model": "doubao-seedream-5-0-260128",
        "prompt": f"{prompt}",
        "sequential_image_generation": "disabled",
        "response_format": "url",
        "size": "2K",
        "stream": False,
        "watermark": False
    }
    
    response = requests.post(url, headers=headers, json=data, timeout=(10, 180))
    code = response.status_code
    results = response.json()
    
    if code == 200:
        img_url = results['data'][0]['url']
        img_response = requests.get(img_url, timeout=(10, 120))
        
        save_dir = "/opt/nginx/images"
        os.makedirs(save_dir, exist_ok=True)
        
        timestamp = int(time.time())
        filename = f"{timestamp}_seedream_regenerated.jpg"
        filepath = os.path.join(save_dir, filename)
        
        with open(filepath, 'wb') as f:
            f.write(img_response.content)
        
        print(f"重新生成的图片已保存到: {filepath}")
        img_link = f'{load_settings().storage.public_base}/images/{filename}'
        

        customer = await get_client_by_phone(phone_number=ChatID)
        project_info = str(customer.get('project_info', '暂时未获取项目信息'))
        
        return {
            "success": True,
            "img_link": img_link,
            "img_url": img_url,
            "img_path": filepath,
            "project_info": project_info,
            "prompt_used": prompt
        }
    else:
        return {
            "success": False,
            "error": "Failed to generate image"
        }
