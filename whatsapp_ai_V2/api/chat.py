from fastapi import APIRouter, HTTPException
import requests
import os
import uuid
from datetime import datetime
import asyncio
import httpx
import aiofiles
from pathlib import Path
import logging
import magic
from dotenv import load_dotenv
from config.settings import load_settings

_M = load_settings().media


# ====================== 多媒体解析的并发保护 ======================
# 背景：客户一次发 10 多张图片时，n8n 会为每张图起一条执行，
# 每条都卡在「解析多媒体」上（智谱异步任务 + 轮询，最慢 150 秒），
# n8n 的执行槽位被占满 → 其他客户的消息全被堵住，表现为整条链路卡死。
# 这里做三件事：
#   ① 全局最多同时解析 N 张
#   ② 同一个客户最多同时解析 M 张（超了立刻返回，不排队）
#   ③ 同一个 URL 解析过一次就复用（重试/重复投递不重复花钱）
_MEDIA_GLOBAL_LIMIT = _M.parse_global_limit
_MEDIA_PER_CHAT_LIMIT = _M.parse_per_chat_limit
_media_global_sem = asyncio.Semaphore(max(1, _MEDIA_GLOBAL_LIMIT))
_media_inflight = {}          # chat_key -> 正在解析的数量
_media_cache = {}             # url -> description
_MEDIA_CACHE_MAX = 500
load_dotenv()

def _media_chat_key(context: str, url: str) -> str:
    """从 n8n 传来的 context 里取出 ChatID，取不到就用 URL 当键"""
    try:
        import re as _re
        m = _re.search(r"ChatID:\s*([^\s\n,]+)", context or "")
        if m:
            return m.group(1).strip()
    except Exception:
        pass
    return (url or "")[:120]


chat_router = APIRouter(
    prefix="/chat",  # 接口前缀，最终接口路径会是 /chat/chat_history、/chat/new_chat
    tags=["聊天相关接口"],  # 接口文档分类标签
    responses={404: {"description": "Not found"}},  # 通用响应配置
)




voice_url = "https://api.siliconflow.cn/v1/audio/transcriptions"



# ====================== 【核心配置：适配你的服务器】 ======================
# 本地保存路径（与你的 docker 挂载目录完全一致）
LOCAL_IMAGE_PATH = "/opt/nginx/images"
LOCAL_VIDEO_PATH = "/opt/nginx/video"

# 自动生成的公网 URL 前缀（改成你自己的服务器 IP/域名）
SERVER_URL_PREFIX = load_settings().storage.public_base

# 自动创建文件夹（防止目录不存在报错）
os.makedirs(LOCAL_IMAGE_PATH, exist_ok=True)
os.makedirs(LOCAL_VIDEO_PATH, exist_ok=True)

# ====================== 【工具函数：下载 + 生成公网链接】 ======================
def save_whatsapp_media(url: str, media_type: str) -> str:
    """
    下载 WhatsApp 媒体 -> 保存到服务器本地 -> 返回公网可访问 URL
    """
    try:
        # 1. 下载 WhatsApp 媒体（带请求头，模拟浏览器访问）
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": "https://web.whatsapp.com"
        }
        resp = requests.get(url, headers=headers, timeout=30)
        resp.raise_for_status()

        # 2. 生成唯一文件名（防止重名）
        file_id = str(uuid.uuid4())
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")

        # 3. 根据类型保存到对应目录
        if media_type == "image":
            filename = f"{timestamp}_{file_id}.jpg"
            save_path = os.path.join(LOCAL_IMAGE_PATH, filename)
            public_url = f"{SERVER_URL_PREFIX}/images/{filename}"

        elif media_type == "video":
            filename = f"{timestamp}_{file_id}.mp4"
            save_path = os.path.join(LOCAL_VIDEO_PATH, filename)
            public_url = f"{SERVER_URL_PREFIX}/video/{filename}"

        else:
            raise Exception("不支持的媒体类型")

        # 4. 写入文件到服务器
        with open(save_path, "wb") as f:
            f.write(resp.content)

        print(f"✅ 媒体已保存：{save_path}")
        print(f"🌍 公网访问链接：{public_url}")

        # 5. 返回模型可直接访问的公网 URL
        return public_url

    except Exception as e:
        raise Exception(f"下载/保存媒体失败：{str(e)}")



vlm_prompt = '''
Consider with the context, analyze this media message briefly. May be related to the display product.
Just describe the core display screen application scene: LED or LCD touch screen? outdoor or indoor use? Installation location.
If there is no explicit textual specification, do not guess the LED pixel pitch.

Note: If the image is completely unrelated to display screens, simply give a general description of the image and emphasize at the end that the image has nothing to do with display products and can be largely ignored.
'''

class UnsupportedMediaTypeError(Exception):
    """不支持的媒体类型异常"""
    pass

ZHIPU_API_URL = "https://open.bigmodel.cn/api/paas/v4/async/chat/completions"
ZHIPU_RESULT_URL = "https://open.bigmodel.cn/api/paas/v4/async-result/{task_id}"
ZHIPU_API_KEY = os.environ["ZHIPU_API_KEY"]
SILICONFLOW_API_KEY = os.environ["SILICONFLOW_API_KEY"]

async def poll_zhipu_result(task_id: str, max_attempts: int = 0, delay: float = 0.0):
    """
    轮询智谱异步任务结果

    超时从「30 次 × 5 秒 = 150 秒」收紧到可配置（默认 12 次 × 3 秒 ≈ 36 秒）：
    客户一次发十几张图时，单张解析太久会把 n8n 的执行槽位全占满。
    """
    if not max_attempts:
        max_attempts = _M.vlm_poll_attempts
    if not delay:
        delay = _M.vlm_poll_delay
    result_url = ZHIPU_RESULT_URL.format(task_id=task_id)
    headers = {
        "Authorization": f"Bearer {ZHIPU_API_KEY}",
        "Content-Type": "application/json"
    }
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        for attempt in range(max_attempts):
            try:
                await asyncio.sleep(delay)
                print(f"轮询任务结果... 尝试 {attempt + 1}/{max_attempts}")
                
                response = await client.get(result_url, headers=headers)
                
                if response.status_code == 200:
                    data = response.json()
                    
                    # 检查是否已经返回了完整结果
                    # 如果有choices字段，说明任务已完成
                    if "choices" in data and data["choices"]:
                        content = data["choices"][0].get("message", {}).get("content", "")
                        if content:
                            print("成功获取到解析结果")
                            return content
                        else:
                            print("返回结果中content为空")
                            return "未能获取到有效内容"
                    else:
                        # 任务可能还在处理中
                        print(f"任务处理中... 当前返回数据: {data.get('task_status', 'unknown')}")
                        continue
                elif response.status_code == 404:
                    # 任务不存在或还未生成
                    print(f"任务未就绪 (404)，继续等待...")
                    continue
                else:
                    print(f"查询结果失败，状态码: {response.status_code}")
                    response.raise_for_status()
                    
            except httpx.HTTPStatusError as e:
                print(f"HTTP错误: {e}")
                if attempt == max_attempts - 1:
                    raise
            except Exception as e:
                print(f"轮询出错: {str(e)}")
                if attempt == max_attempts - 1:
                    raise
                
    return "异步任务超时，未获取到结果"

@chat_router.post("/media")
async def analyze_whatsapp_media(
    url: str, 
    media_type: str, 
    context: str, 
    prompt: str = vlm_prompt
):
    """
    分析 WhatsApp 图片/视频 URL（自动适配类型）- 使用智谱GLM-5V-Turbo

    并发保护：客户一次发十几张图时，不让每条执行都卡在解析上（会把 n8n 堵死）。
    """
    chat_key = _media_chat_key(context, url)

    # ① 同一个 URL 解析过 → 直接复用
    if url in _media_cache:
        return {"status": "success", "description": _media_cache[url], "cached": True}

    # ② 同一个客户同时在解析的图片太多 → 立刻返回，不占着执行槽位
    if _media_inflight.get(chat_key, 0) >= _MEDIA_PER_CHAT_LIMIT:
        print(f"[多媒体] {chat_key} 同时解析超过 {_MEDIA_PER_CHAT_LIMIT} 张，跳过这一张")
        return {
            "status": "fail",
            "description": "Several images arrived at the same time. This one was skipped; "
                           "reply to the customer normally and ask which one is the priority.",
            "skipped": True,
        }

    _media_inflight[chat_key] = _media_inflight.get(chat_key, 0) + 1
    try:
        # ③ 全局并发上限
        async with _media_global_sem:
            return await _analyze_media_inner(url, media_type, context, prompt)
    finally:
        left = _media_inflight.get(chat_key, 0) - 1
        if left <= 0:
            _media_inflight.pop(chat_key, None)
        else:
            _media_inflight[chat_key] = left


async def _analyze_media_inner(url: str, media_type: str, context: str, prompt: str):
    try:
        # 将同步的 save_whatsapp_media 放到线程池执行
        public_url = await asyncio.to_thread(save_whatsapp_media, url, media_type)
        
        print(f"处理后的URL: {public_url}")
        
        # 构造 GLM-5V-Turbo 请求参数
        content = []
        
        # 添加媒体内容（图片或视频）
        if media_type == "image":
            content.append({
                "type": "image_url",
                "image_url": {"url": public_url}
            })
        elif media_type == "video":
            content.append({
                "type": "video_url",
                "video_url": {"url": public_url}
            })
        else:
            return {"status": "fail", "description": "The other party sent a document or voice; currently unable to analyze it. Transfer to human sales immediately."}
        
        # 添加文本提示
        content.append({
            "type": "text",
            "text": f"{prompt}\nContext: {context}"
        })
        
        # 构造请求payload
        payload = {
            "model": "glm-5v-turbo",
            "messages": [
                {
                    "role": "user",
                    "content": content
                }
            ]
        }
        
        headers = {
            "Authorization": f"Bearer {ZHIPU_API_KEY}",
            "Content-Type": "application/json"
        }
        
        print('开始异步解析多媒体...')
        
        # 使用 httpx 进行异步HTTP请求
        async with httpx.AsyncClient(timeout=30.0) as client:
            # 提交异步任务
            response = await client.post(
                ZHIPU_API_URL,
                json=payload,
                headers=headers
            )
            response.raise_for_status()
            
            # 解析响应，获取task_id
            task_data = response.json()
            task_id = task_data.get("id")
            task_status = task_data.get("task_status")
            
            print(f"异步任务已创建，任务ID: {task_id}, 状态: {task_status}")
            
            # 轮询获取结果
            if task_id:
                result_content = await poll_zhipu_result(task_id)
                print('解析多媒体成功')
                # 缓存结果：同一个 URL 不再重复解析
                try:
                    if len(_media_cache) >= _MEDIA_CACHE_MAX:
                        _media_cache.pop(next(iter(_media_cache)))
                    _media_cache[url] = result_content
                except Exception:
                    pass
                return {"status": "success", "description": result_content}
            else:
                return {"status": "fail", "description": "未能获取到任务ID"}
        
    except httpx.HTTPStatusError as e:
        error_msg = f"HTTP错误: {e.response.status_code} - {e.response.text}"
        print(error_msg)
        return {"status": "fail", "description": f"VLM fail {error_msg}"}
    except Exception as e:
        error_msg = f"VLM fail {str(e)}"
        print(error_msg)
        return {"status": "fail", "description": error_msg}
    




    
# 配置日志
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

@chat_router.post("/voice")
async def speech2text(audio_url: str):
    logger.info(f"=== 开始语音识别流程 ===")
    logger.info(f"接收到的音频URL: {audio_url}")
    
    full_path = None
    file_saved = False  # 标记文件是否成功保存
    
    try:
        # ===== 步骤1: 下载音频文件 =====
        logger.info("步骤1: 开始下载音频文件...")
        
        async with httpx.AsyncClient(timeout=30.0) as client:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            }
            response = await client.get(audio_url, headers=headers)
            response.raise_for_status()
            
            logger.info(f"✅ 文件下载成功，大小: {len(response.content)} 字节")
        
        # ===== 步骤2: 保存音频文件 =====
        logger.info("步骤2: 开始保存音频文件...")
        
        # 获取当前工作目录
        current_dir = os.getcwd()
        logger.info(f"当前工作目录: {current_dir}")
        
        save_path = './Voice'
        # 转换为绝对路径便于调试
        abs_save_path = os.path.abspath(save_path)
        logger.info(f"保存目录(相对): {save_path}")
        logger.info(f"保存目录(绝对): {abs_save_path}")
        
        # 检查目录是否存在，不存在则创建
        if not os.path.exists(abs_save_path):
            logger.info(f"目录不存在，正在创建: {abs_save_path}")
            os.makedirs(abs_save_path, exist_ok=True)
            logger.info(f"✅ 目录创建成功")
        else:
            logger.info(f"✅ 目录已存在: {abs_save_path}")
        
        # 检查目录权限
        logger.info(f"目录可写: {os.access(abs_save_path, os.W_OK)}")
        logger.info(f"目录可读: {os.access(abs_save_path, os.R_OK)}")
        
        file_name = f"audio_{uuid.uuid4().hex[:8]}.mp3"
        full_path = os.path.join(abs_save_path, file_name)
        logger.info(f"完整文件路径: {full_path}")
        
        # 检查文件是否已存在
        if os.path.exists(full_path):
            logger.warning(f"⚠️ 文件已存在，将被覆盖: {full_path}")
        
        # 写入文件
        try:
            async with aiofiles.open(full_path, 'wb') as f:
                logger.info(f"开始写入文件...")
                await f.write(response.content)
                # 强制刷新缓冲区
                await f.flush()
                logger.info(f"✅ 文件写入完成")
        except Exception as write_error:
            logger.error(f"❌ 文件写入失败: {write_error}")
            raise
        
        # 验证文件是否真的存在
        if os.path.exists(full_path):
            file_size = os.path.getsize(full_path)
            logger.info(f"✅ 文件验证成功: {full_path}, 大小: {file_size} 字节")
            file_saved = True
        else:
            logger.error(f"❌ 文件验证失败: 文件不存在 {full_path}")
            raise Exception("文件保存后验证失败")
        
        # 列出目录内容
        logger.info(f"目录 {abs_save_path} 内容:")
        try:
            dir_contents = os.listdir(abs_save_path)
            for item in dir_contents:
                item_path = os.path.join(abs_save_path, item)
                if os.path.isfile(item_path):
                    logger.info(f"  - 文件: {item} ({os.path.getsize(item_path)} 字节)")
                else:
                    logger.info(f"  - 目录: {item}")
        except Exception as list_error:
            logger.error(f"列出目录内容失败: {list_error}")
        
        # ===== 步骤3: 调用语音识别API 硅基流动 =====
        logger.info("步骤3: 开始调用语音识别API...")
        
        async with httpx.AsyncClient(timeout=60.0) as client:
            headers = {
                "Authorization": f"Bearer {SILICONFLOW_API_KEY}"
            }
            
            # ===== 步骤4: 读取音频文件 =====
            logger.info("步骤4: 读取音频文件内容...")
            
            # 再次确认文件存在
            if not os.path.exists(full_path):
                logger.error(f"❌ 读取前文件不存在: {full_path}")
                raise Exception(f"文件在读取前丢失: {full_path}")
            
            async with aiofiles.open(full_path, 'rb') as audio_file:
                file_content = await audio_file.read()
                logger.info(f"✅ 文件读取成功，大小: {len(file_content)} 字节")
            
            # ===== 步骤5: 准备API请求 =====
            logger.info("步骤5: 准备API请求数据...")
            
            files = {
                "file": ("audio.mp3", file_content, "audio/mpeg"),
                "model": (None, "FunAudioLLM/SenseVoiceSmall")
            }
            
            # ===== 步骤6: 发送API请求 =====
            logger.info("步骤6: 发送POST请求到语音识别API...")
            
            response = await client.post(voice_url, headers=headers, files=files)
            
            logger.info(f"API响应状态码: {response.status_code}")
            result = response.json()
            logger.info(f"API响应: {result}")
        
        # ===== 步骤7: 清理临时文件 =====
        logger.info("步骤7: 清理临时文件...")
        
        if full_path and os.path.exists(full_path):
            logger.info(f"正在删除文件: {full_path}")
            os.remove(full_path)
            
            # 验证删除
            if not os.path.exists(full_path):
                logger.info(f"✅ 临时文件已删除: {full_path}")
            else:
                logger.error(f"❌ 文件删除失败: {full_path}")
        else:
            logger.warning(f"⚠️ 文件不存在，无需删除: {full_path}")
        
        # ===== 步骤8: 返回结果 =====
        logger.info("步骤8: 返回识别结果...")
        
        if 'text' in result:
            return {"status": "success", "message": result['text']}
        else:
            error_msg = result.get('message', '未知错误')
            logger.error(f"❌ API返回错误: {error_msg}")
            return {"status": "error", "message": error_msg, "detail": result}
        
    except Exception as e:
        logger.error(f"❌ 异常: {e}")
        # 异常时也尝试清理
        if full_path and os.path.exists(full_path):
            try:
                os.remove(full_path)
                logger.info(f"✅ 异常清理: 删除文件 {full_path}")
            except Exception as cleanup_error:
                logger.error(f"❌ 清理失败: {cleanup_error}")
        raise HTTPException(status_code=500, detail=f"语音解析失败: {str(e)}")





#解析pdf接口, 我发现这个接口处理的pdf_url有点问题，现在改用我服务器的url，做一个中转
# 帮我增加一步先将参数的pdf_url下载到本地/opt/nginx/pdf  会自动生成公开 PDF 地址（这里不用管） 
# 再将这个url提交解析pdf任务

@chat_router.post("/pdf")
async def pdf2md(pdf_url: str):
    """
    PDF -> Markdown（MinerU 云端 OCR）

    改进（解决超时和页数限制）：
      1. 分段提交：每 3 页一组，页数不再受限
      2. 并发提交：最多 3 组同时跑，总耗时接近最慢的一组
      3. 单段超时 180 秒，超时重试 1 次
      4. 结果按页序拼接
      5. 失败也返回 200（state=failed），不让 n8n 工作流中断
    """
    import hashlib
    import uuid as _uuid
    from pathlib import Path as _Path

    PAGES_PER_CHUNK = 3
    MAX_CONCURRENT = 3
    CHUNK_TIMEOUT = 180
    MAX_PAGES_HARD_LIMIT = 200
    MINERU_SUBMIT = "https://mineru.net/api/v1/agent/parse/url"
    CACHE_DIR = _Path("/opt/nginx/pdfmd")

    local_pdf_path = None
    try:
        pdf_storage_dir = _Path("/opt/nginx/pdf")
        pdf_storage_dir.mkdir(parents=True, exist_ok=True)
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

        # ===== 缓存：同一个 pdf_url 只解析一次 =====
        cache_key = hashlib.md5(str(pdf_url).encode("utf-8")).hexdigest()
        cache_file = CACHE_DIR / f"{cache_key}.md"
        if cache_file.exists() and cache_file.stat().st_size > 0:
            print(f"[PDF] 命中缓存 {cache_file.name}")
            return {"state": "success", "text": cache_file.read_text(encoding="utf-8", errors="ignore")}

        async with httpx.AsyncClient(timeout=60.0) as client:
            # ===== 1. 下载到本地 =====
            print(f"[PDF] 开始下载: {pdf_url}")
            original_filename = str(pdf_url).split("/")[-1].split("?")[0] or _uuid.uuid4().hex
            if len(original_filename) > 100:
                original_filename = _uuid.uuid4().hex
            local_pdf_path = pdf_storage_dir / f"{_uuid.uuid4().hex}_{original_filename}"

            async with client.stream("GET", pdf_url) as response:
                response.raise_for_status()
                async with aiofiles.open(local_pdf_path, "wb") as f:
                    async for chunk in response.aiter_bytes(chunk_size=8192):
                        await f.write(chunk)

            file_type = detect_file_type(local_pdf_path)
            print(f"[PDF] 文件类型: {file_type}")

            if file_type != "pdf":
                if local_pdf_path.exists():
                    local_pdf_path.unlink()
                return {
                    "state": "skipped",
                    "text": (
                        f"当前仅支持PDF文件解析，检测到文件类型为: {file_type}，已跳过处理; "
                        "直接告知对方当前为公司的非营业时间，暂时由ai客服接管无法处理非pdf文档；"
                        "您的需要会由我们人工客服在上班时间内确认"
                    ),
                }

            if local_pdf_path.suffix.lower() != ".pdf":
                new_path = local_pdf_path.with_suffix(".pdf")
                local_pdf_path.rename(new_path)
                local_pdf_path = new_path

            local_pdf_url = f"{load_settings().storage.public_base}/pdf/{local_pdf_path.name}"
            print(f"[PDF] 本地URL: {local_pdf_url}")

            # ===== 2. 页数 =====
            total_pages = 0
            try:
                import re as _re
                with open(local_pdf_path, "rb") as f:
                    head = f.read(4 * 1024 * 1024)
                total_pages = len(_re.findall(rb"/Type\s*/Page[^s]", head))
            except Exception as _e:
                print(f"[PDF] 页数识别失败（按 1 页处理）: {_e}")
            if total_pages <= 0:
                total_pages = 1
            total_pages = min(total_pages, MAX_PAGES_HARD_LIMIT)
            print(f"[PDF] 总页数: {total_pages}")

            chunks = []
            p_start = 1
            while p_start <= total_pages:
                p_end = min(p_start + PAGES_PER_CHUNK - 1, total_pages)
                chunks.append((p_start, p_end))
                p_start = p_end + 1
            print(f"[PDF] 分成 {len(chunks)} 段: {chunks}")

            # ===== 3. 单段解析 =====
            async def parse_chunk(client_: httpx.AsyncClient, p_from: int, p_to: int) -> str:
                data = {
                    "url": local_pdf_url,
                    "language": "ch",
                    "page_range": f"{p_from}-{p_to}",
                    "enable_table": True,
                    "is_ocr": True,
                    "enable_formula": False,
                }
                for attempt in (1, 2):
                    try:
                        res = await client_.post(MINERU_SUBMIT, json=data, timeout=60.0)
                        res.raise_for_status()
                        task_id = (res.json().get("data") or {}).get("task_id")
                        if not task_id:
                            print(f"[PDF] 段 {p_from}-{p_to} 没拿到 task_id")
                            return ""
                        task_url = f"https://mineru.net/api/v1/agent/parse/{task_id}"
                        started = asyncio.get_event_loop().time()
                        while True:
                            elapsed = asyncio.get_event_loop().time() - started
                            if elapsed > CHUNK_TIMEOUT:
                                print(f"[PDF] 段 {p_from}-{p_to} 超时（{CHUNK_TIMEOUT}秒）")
                                break
                            try:
                                r2 = await client_.get(task_url, timeout=15.0)
                                r2.raise_for_status()
                                d2 = (r2.json().get("data") or {})
                                if d2.get("state") == "done":
                                    md_url = d2.get("markdown_url")
                                    if not md_url:
                                        print(f"[PDF] 段 {p_from}-{p_to} 没有 markdown_url")
                                        return ""
                                    md_res = await client_.get(md_url, timeout=60.0)
                                    md_res.raise_for_status()
                                    print(f"[PDF] 段 {p_from}-{p_to} 完成（第 {attempt} 次）")
                                    return md_res.text
                            except httpx.HTTPStatusError as e:
                                print(f"[PDF] 段 {p_from}-{p_to} 查询失败: {e}")
                            await asyncio.sleep(3)
                    except Exception as e:
                        print(f"[PDF] 段 {p_from}-{p_to} 第 {attempt} 次异常: {e}")
                        if attempt == 1:
                            await asyncio.sleep(2)
                return ""

            # ===== 4. 并发（限流）=====
            sem = asyncio.Semaphore(MAX_CONCURRENT)
            async def guarded(client_: httpx.AsyncClient, p_from: int, p_to: int):
                async with sem:
                    return await parse_chunk(client_, p_from, p_to)

            results = await asyncio.gather(*[guarded(client, a, b) for a, b in chunks])
            parts = [r for r in results if r and r.strip()]

            if not parts:
                raise Exception("所有分段都解析失败")

            md_text = "\n\n".join(parts)
            try:
                cache_file.write_text(md_text, encoding="utf-8")
                print(f"[PDF] 已缓存 {cache_file.name}")
            except Exception as _ce:
                print(f"[PDF] 写缓存失败: {_ce}")

            ok = sum(1 for r in results if r and r.strip())
            print(f"[PDF] 解析完成: {ok}/{len(chunks)} 段成功, {len(md_text)} 字符")
            return {"state": "success", "text": md_text}

    except Exception as e:
        # ⚠️ 不抛错，避免 n8n 工作流中断（客户就收不到回复了）
        print(f"[PDF] 解析失败（已捕获，不影响 AI 回复）: {e}")
        return {"state": "failed", "text": f"PDF 解析失败: {str(e)[:200]}"}
    finally:
        if local_pdf_path and local_pdf_path.exists():
            try:
                local_pdf_path.unlink()
            except Exception:
                pass


def detect_file_type(file_path: Path) -> str:
    """
    检测文件类型
    返回: 'pdf', 'doc', 'docx', 'xls', 'xlsx', 'txt', 'image', 'other' 等
    """
    try:
        # 使用magic库检测MIME类型
        mime = magic.from_file(str(file_path), mime=True)
        
        # 根据MIME类型判断
        if mime == 'application/pdf':
            return 'pdf'
        elif mime in ['application/msword', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document']:
            return 'doc'
        elif mime in ['application/vnd.ms-excel', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet']:
            return 'xls'
        elif mime.startswith('image/'):
            return 'image'
        elif mime.startswith('text/'):
            return 'text'
        else:
            # 如果magic无法识别，尝试通过文件扩展名判断（作为备用）
            suffix = file_path.suffix.lower()
            if suffix == '.pdf':
                return 'pdf'
            elif suffix in ['.doc', '.docx']:
                return 'doc'
            elif suffix in ['.xls', '.xlsx']:
                return 'xls'
            else:
                return 'unknown'
    except Exception as e:
        print(f"文件类型检测失败: {e}")
        # 如果检测失败，尝试通过扩展名判断
        suffix = file_path.suffix.lower()
        if suffix == '.pdf':
            return 'pdf'
        elif suffix in ['.doc', '.docx']:
            return 'doc'
        elif suffix in ['.xls', '.xlsx']:
            return 'xls'
        else:
            return 'unknown'
