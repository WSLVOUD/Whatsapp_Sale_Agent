"""Phase 25 · 文生图接口（从 follow_system_service 抽出）。"""
import json
import os
from time import time

import aiohttp

from config.settings import load_settings


def _cfg():
    return load_settings().image


async def impl_text2img(prompt: str  = ""):
    key = _cfg().api_key
    if not key:
        return {"state": "failed", "response": "图片生成失败: 缺少 silicon_api_key（检查 .env）"}

    url = "https://api.siliconflow.cn/v1/images/generations"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {key}",
    }
    new_prompt = prompt + "\n" + (
        "Ensure the dimensions of the screen, the surrounding environment, and the "
        "proportional size of the characters are accurate.")
    models = ["Qwen/Qwen-Image", "Kwai-Kolors/Kolors"]
    data = {"prompt": new_prompt, "image_size": "1280x720", "batch_size": 1}

    last_err = ""
    async with aiohttp.ClientSession() as session:
        for model in models:
            body = dict(data, model=model)
            try:
                async with session.post(
                        url, headers=headers, json=body,
                        timeout=aiohttp.ClientTimeout(total=180)) as response:
                    code = response.status
                    text = await response.text()
                    if code != 200:
                        last_err = f"HTTP {code}: {text[:300]}"
                        print(f"[文生图] {model} 失败 {last_err}")
                        continue
                    results = json.loads(text)
                    images = results.get("images") or results.get("data") or []
                    if not images:
                        last_err = f"返回里没有图片: {text[:200]}"
                        print(f"[文生图] {model} {last_err}")
                        continue
                    img_url = images[0].get("url")
                    if not img_url:
                        last_err = f"没有 url 字段: {text[:200]}"
                        continue

                    async with session.get(img_url) as img_response:
                        if img_response.status != 200:
                            last_err = f"下载图片失败 HTTP {img_response.status}"
                            print(f"[文生图] {last_err}")
                            continue
                        img_content = await img_response.read()

                    save_dir = _cfg().dir or "/opt/nginx/images"
                    os.makedirs(save_dir, exist_ok=True)
                    timestamp = int(time())
                    filename = f"{timestamp}_human.jpg"
                    filepath = os.path.join(save_dir, filename)
                    with open(filepath, "wb") as f:
                        f.write(img_content)

                    image_base = (_cfg().public_base or "http://127.0.0.1:8080/images").rstrip("/")
                    img_link = f"{image_base}/{filename}"
                    print(f"[文生图] 成功 模型={model} 大小={len(img_content)//1024}KB")
                    return {"state": "success", "response": img_link}
            except Exception as e:
                last_err = f"{type(e).__name__}: {e}"
                print(f"[文生图] {model} 异常 {last_err}")
                continue

    return {"state": "failed", "response": f"图片生成失败: {last_err}"}
