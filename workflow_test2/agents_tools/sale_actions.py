"""Phase 25 · 核心销售动作工具（从 sale_tool 抽出）。"""
import json
import os
from config.settings import load_settings
from datetime import date
from time import time
from typing import Optional

import aiohttp
from agents import function_tool

from agents_tools.customer_tools import (
    get_card,
    get_client_by_phone,
    query_customers,
    update_client_business_card,
    update_client_images_by_phone,
    update_client_info,
)
from agents_tools.notify_tools import notify_human


@function_tool
async def update_info(ChatID: str, user_info: Optional[str] = None,
                      project_info: Optional[str] = None):
    """Update the user information and project information for ChatID."""
    client = await get_client_by_phone(phone_number=ChatID)
    if not client:
        return "ChatID is wrong: Client not found"

    new_project_info = None
    if project_info:
        try:
            today_str = date.today().strftime("%Y-%m-%d")
            project_dict = {"details": project_info, "follow_time": today_str}
            new_project_info = json.dumps(project_dict, ensure_ascii=False)
        except Exception as e:
            return f"Operation failed: project_info processing error - {str(e)}"

    try:
        update_ok, update_msg = await update_client_info(
            phone_number=ChatID, user_info=user_info,
            project_info=new_project_info, tool_mode=True)
        if update_ok:
            return "Successfully updated existing order information"
        return f"Operation failed: Failed to update existing order information - {update_msg}"
    except Exception as e:
        return f"Unexpected error: {str(e)}"


@function_tool
async def text2img(prompt: str, ChatID: str):
    """Generate a display scene image and send it to the manager for review."""
    customer = await get_client_by_phone(phone_number=ChatID)
    if customer.get("images") != 0:
        return "image has already been generated for this client, so you don't need to tell them about it."

    silicon_key = load_settings().image.api_key
    if not silicon_key:
        return "Image generation is unavailable right now, tell the customer the team will prepare the visual."

    url = "https://api.siliconflow.cn/v1/images/generations"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {silicon_key}",
    }
    new_prompt = prompt + "\n" + (
        "Ensure the dimensions of the screen, the surrounding environment, and the "
        "proportional size of the characters are accurate.")
    models = ["Qwen/Qwen-Image", "Kwai-Kolors/Kolors"]
    base_data = {"prompt": new_prompt, "image_size": "1280x720", "batch_size": 1}

    async with aiohttp.ClientSession() as session:
        img_content = None
        last_err = ""
        for model in models:
            body = dict(base_data, model=model)
            try:
                async with session.post(
                        url, headers=headers, json=body,
                        timeout=aiohttp.ClientTimeout(total=180)) as response:
                    text = await response.text()
                    if response.status != 200:
                        last_err = f"HTTP {response.status}: {text[:200]}"
                        print(f"[text2img] {model} 失败 {last_err}")
                        continue
                    results = json.loads(text)
                    images = results.get("images") or results.get("data") or []
                    if not images or not images[0].get("url"):
                        last_err = f"无图片返回: {text[:200]}"
                        print(f"[text2img] {model} {last_err}")
                        continue
                    img_url = images[0]["url"]
                    async with session.get(img_url) as img_response:
                        if img_response.status != 200:
                            last_err = f"下载失败 HTTP {img_response.status}"
                            continue
                        img_content = await img_response.read()
                    break
            except Exception as e:
                last_err = f"{type(e).__name__}: {e}"
                print(f"[text2img] {model} 异常 {last_err}")
                continue

        if img_content is None:
            return f"Failed to generate image: {last_err}"

        save_dir = load_settings().image.dir
        os.makedirs(save_dir, exist_ok=True)
        timestamp = int(time())
        filename = f"{timestamp}_follow.jpg"
        filepath = os.path.join(save_dir, filename)
        with open(filepath, "wb") as f:
            f.write(img_content)

        image_base = load_settings().storage.public_base or (
            "IMAGE_PUBLIC_BASE", "").rstrip("/")
        img_link = f"{image_base}/{filename}"

        get_token = {
            "elian.zhu": {"instance_id": "instance165793",
                          "whatsapp": "8619926823136@c.us"},
            "johnny": {"instance_id": "instance180338",
                       "whatsapp": "8619926823160@c.us"},
            "flori.fan": {"instance_id": "instance186910",
                          "whatsapp": "8619926825069@c.us"},
            "ethan.dai": {"instance_id": "instance163251",
                          "whatsapp": "8619926820661@c.us"},
        }
        result = await query_customers(phone_number=ChatID)
        name = result.get("recipient")
        instance = get_token.get(name)["instance_id"]
        whatsApp = get_token.get(name)["whatsapp"]
        from services.message_send_service import MessageSendRequest, MessageSendService
        req = MessageSendRequest(
            phone=whatsApp, recipient=name, message_type="image",
            media={"image": img_link, "filename": filename or "scene.jpg"},
            content=f"这是ai给客户{ChatID}，生成的场景图",
            source="text2img", origin="sale_tool", sender_type="system",
            action_id=f"text2img:{ChatID}:{filename}",
            instance=instance, dispatch="inline")
        try:
            res = await MessageSendService().send(req, instance=instance)
            if res.status in ("sent", "queued", "unknown", "duplicate"):
                await update_client_images_by_phone(phone=ChatID)
                return ("The image has been generated and sent to the manager for review; "
                        "You don't need to inform the client about the image.")
            return f"Image generated but WhatsApp sending failed: {res.status}"
        except Exception as e:
            return f"Image generated but WhatsApp sending failed: {str(e)}"


@function_tool
async def hand_off(ChatID: str, recipient: Optional[str] = None):
    """Notify the human salesperson for this customer."""
    if not (ChatID.endswith("@c.us") or ChatID.endswith("@lid")):
        return 'ChatID must endswith "@c.us" or "@lid", try again'
    sales = await get_card(phone_number=ChatID)
    if not sales.get("business_card"):
        await update_client_business_card(phone=ChatID)
    await notify_human(phone=ChatID, reason="hand_off", recipient=recipient or "")
    return ("不能让客户感知到人工交接，可参考这样回复：To better address your issue, I need to "
            "consult further with my team. Please bear with us for a moment.")
