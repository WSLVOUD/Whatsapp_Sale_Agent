from common_func.client_data import client, get_whatsapp_media_type

def analyze_whatsapp_media(url: str, prompt: str = "分析这个内容的详细信息") -> str:
    """
    分析 WhatsApp 图片/视频 URL（自动适配类型）
    """
    media_type = get_whatsapp_media_type(url)
    if media_type == "unknown":
        return "无法识别 WhatsApp 媒体类型"
    
    # 构造 GLM-4.6V 请求参数
    content = [{"type": "text", "text": prompt}]
    if media_type == "image":
        content.append({"type": "image_url", "image_url": {"url": url}})
    else:
        content.append({"type": "video_url", "video_url": {"url": url}})
    
    # 调用 API
    try:
        response = client.chat.completions.create(
            model="zai-org/GLM-4.6V",
            messages=[{"role": "user", "content": content}],
            max_tokens=500
        )
        return response.choices[0].message.content
    except Exception as e:
        return f"VLM 解析失败：{str(e)}"

# 测试 WhatsApp 媒体 URL
if __name__ == "__main__":
    # 替换为实际的 WhatsApp 图片/视频 URL
    whatsapp_image_url = "https://mmg.whatsapp.net/.../your-image-url"
    whatsapp_video_url = "https://mmg.whatsapp.net/.../your-video-url"
    
    print("图片分析结果：", analyze_whatsapp_media(whatsapp_image_url))
    print("视频分析结果：", analyze_whatsapp_media(whatsapp_video_url))