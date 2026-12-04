"""Phase 25 · Executor 图片 API（从 executor 抽出）。"""
from fastapi import Query
from fastapi.responses import HTMLResponse


async def impl_send_to_customer(
    chat_id: str = Query(..., description="客户ID"),
    img_link: str = Query(..., description="图片链接"),
    instance_id: str = Query(..., description="实例id"),
    token: str = Query("", description="token（兼容旧调用，服务端不再依赖）"),
):
    from agents_tools.image_tools import send_image_to_customer
    result = send_image_to_customer(
        ChatID=chat_id, img_link=img_link, instance_id=instance_id, token=token)
    if isinstance(result, dict):
        if result.get("ok"):
            return {"state": "success", "message": "图片已发送给客户",
                    "response": result.get("detail")}
        return {"state": "failed", "message": "发送图片失败",
                "response": result.get("detail")}
    return {"state": "success", "message": "图片已发送给客户", "response": result}


async def impl_regenerate_page(
    chat_id: str = Query(..., description="客户ID"),
    old_img_link: str = Query(..., description="原图片链接"),
    project_info: str = Query(..., description="项目信息"),
):
    html_form = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <title>重新生成图片</title>
        <style>
            body {{ font-family: Arial, sans-serif; max-width: 600px;
                margin: 50px auto; padding: 20px; background: #f5f5f5; }}
            .container {{ background: white; padding: 30px; border-radius: 10px;
                box-shadow: 0 2px 10px rgba(0,0,0,0.1); }}
            h2 {{ color: #333; }}
            .info {{ background: #f0f0f0; padding: 10px; margin: 10px 0;
                border-radius: 5px; }}
            .form-group {{ margin: 20px 0; }}
            label {{ display: block; margin-bottom: 5px; font-weight: bold;
                color: #555; }}
            textarea {{ width: 100%; padding: 10px; border: 1px solid #ddd;
                border-radius: 5px; font-size: 14px; box-sizing: border-box;
                font-family: monospace; }}
            button {{ background: #4CAF50; color: white; padding: 12px 30px;
                border: none; border-radius: 5px; cursor: pointer;
                font-size: 16px; }}
            button:hover {{ background: #45a049; }}
            .error {{ color: red; margin-top: 10px; }}
            .success {{ color: green; margin-top: 10px; }}
            img {{ max-width: 100%; margin: 10px 0; border-radius: 5px; }}
        </style>
    </head>
    <body>
        <div class="container">
            <h2>🔄 重新生成图片</h2>
            <div class="info">
                <strong>客户ID：</strong> {chat_id}<br>
                <strong>项目信息：</strong> {project_info}
            </div>
            <form id="regenerateForm">
                <div class="form-group">
                    <label for="prompt">新的图片描述（提示词）：</label>
                    <textarea id="prompt" name="prompt" rows="5"
                        placeholder="请输入您想要的图片描述(使用英文) 例如: A touchscreen for a conference room..."></textarea>
                </div>
                <button type="submit">✨ 生成新图片</button>
            </form>
            <div id="result"></div>
        </div>
        <script>
            document.getElementById('regenerateForm').addEventListener('submit', async (e) => {{
                e.preventDefault();
                const prompt = document.getElementById('prompt').value;
                if (!prompt) {{
                    document.getElementById('result').innerHTML = '<div class="error">请填写图片描述</div>';
                    return;
                }}
                document.getElementById('result').innerHTML = '<div>正在生成图片，请稍候...</div>';
                try {{
                    const response = await fetch('/agents/regenerate_image', {{
                        method: 'POST',
                        headers: {{ 'Content-Type': 'application/json' }},
                        body: JSON.stringify({{
                            chat_id: '{chat_id}',
                            old_img_link: '{old_img_link}',
                            new_prompt: prompt,
                            previous_project_info: '{project_info}'
                        }})
                    }});
                    const data = await response.json();
                    if (data.success) {{
                        document.getElementById('result').innerHTML = `
                            <div class="success">✅ 图片已重新生成并发送邮件给业务员审核！</div>
                            <img src="${{data.new_img_url}}" alt="新生成的图片">
                            <p>新的审核邮件已发送到业务员邮箱，请查收并确认。</p>
                        `;
                    }} else {{
                        document.getElementById('result').innerHTML = `<div class="error">❌ 生成失败：${{data.error}}</div>`;
                    }}
                }} catch (error) {{
                    document.getElementById('result').innerHTML = `<div class="error">❌ 请求失败：${{error.message}}</div>`;
                }}
            }});
        </script>
    </body>
    </html>
    """
    return HTMLResponse(content=html_form, status_code=200)
