"""Phase 25 · 只读话术工具（从 sale_tool 抽出）。"""
import re

import aiofiles
from agents import function_tool


@function_tool
async def read_maintance(customer_type: str) -> str:
    file_path = "./docs/warmth0.txt"
    try:
        async with aiofiles.open(file_path, "r", encoding="utf-8") as f:
            content = await f.read()
        pattern = r'# <(.*?)>\n(.*?)(?=\n# <|$)'
        matches = re.findall(pattern, content, re.DOTALL)
        for t, content in matches:
            if t == customer_type:
                print(f'*****选取话术模板{customer_type}*****')
                return content.strip()
    except FileNotFoundError:
        raise FileNotFoundError(f"话术文件未找到: {file_path}")


@function_tool
async def read_activate() -> str:
    file_path = "./docs/warmth1.txt"
    try:
        async with aiofiles.open(file_path, "r", encoding="utf-8") as f:
            return await f.read()
    except FileNotFoundError:
        raise FileNotFoundError(f"话术文件未找到: {file_path}")


@function_tool
async def read_force_order() -> str:
    file_path = "./docs/warmth2.txt"
    try:
        async with aiofiles.open(file_path, "r", encoding="utf-8") as f:
            return await f.read()
    except FileNotFoundError:
        raise FileNotFoundError(f"话术文件未找到: {file_path}")
