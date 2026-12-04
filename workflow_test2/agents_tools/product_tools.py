"""Phase 25 · LED/控制器产品查询工具（从 sale_tool 抽出）。"""
from agents import function_tool


@function_tool
def get_controller():
    """Reference for responses about controller products."""
    file_path = "./docs/controller.txt"
    with open(file_path, "r", encoding="utf-8") as f:
        return f.read()


@function_tool
async def get_LEDs(led_type: str, ChatID: str):
    """Query the parameters of a specific LED model."""
    from agents_tools import sale_tool as _st

    file_path = "./docs/LED.txt"
    _st.LAST_MATCH_TYPE[ChatID] = "LED"
    client = await _st.get_client_by_phone(phone_number=ChatID)
    if not client:
        print(f"[get_LEDs] 未查到客户 {ChatID}，仍返回产品参数")

    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    for block in content.split("##"):
        block = block.strip()
        if not block:
            continue
        lines = block.split("\n")
        first_line = lines[0].strip() if lines else ""
        if not first_line.startswith("Display Type:"):
            continue
        display_type_full = first_line.replace("Display Type:", "").strip()
        if not _st._product_type_matches(led_type, display_type_full):
            continue

        hint = '''
hint:

When recommending products to customers, do not specify a particular model like "TW31-COB-DB"
just mention the product like "TW31-COB seris"

There is no need to specify the TW model or the P value. Simply state the parameter range.
Tell the customer: The specific model will be selected by our manager for you.
'''
        if led_type == "Rental LED":
            hint_rental = '''
hint:
Rental LED products are intended for sale, not for rent. The term 'rental' in the product name refers only to the product category or type, and does not indicate that the products are available for hire

When recommending products to customers, do not specify a particular model like "TW31-COB-DB"
just mention the product like "TW31-COB seris"

There is no need to specify the TW model or the P value. Simply state the parameter range.
Tell the customer: The specific model will be selected by our manager for you.
'''
            return block + "\n" + hint_rental
        return block + "\n" + hint

    return "未找到对应的 LED 类型，确保输入正确，没有多余空格"


@function_tool
async def get_ifp(ifp_type: str, ChatID: str):
    """Query the OMNIAI product data for the IFP business."""
    file_path = "./docs/OMINIAI_IFP.txt"
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = f.read()
    except Exception as e:
        print(f"[get_ifp] 读取产品文件失败: {e}")
        return ("Product data is temporarily unavailable, please tell the customer "
                "our team will confirm the details.")

    key = (ifp_type or "").strip().lower()
    print(f"[get_ifp] 查询: {ifp_type!r} 客户={ChatID!r}")
    if not key or key == "all" or "summary" in key:
        return content

    blocks = []
    current_title, buffer = None, []
    for line in content.splitlines():
        if line.startswith("## "):
            if current_title is not None:
                blocks.append((current_title, "\n".join(buffer).strip()))
            current_title = line[3:].strip()
            buffer = []
        elif current_title is not None:
            buffer.append(line)
    if current_title is not None:
        blocks.append((current_title, "\n".join(buffer).strip()))

    aliases = {
        "ifp": "interactive flat panel", "panel": "interactive flat panel",
        "flat panel": "interactive flat panel", "mic": "microphone",
        "microphone": "microphone", "lavalier": "lavalier",
        "camera": "camera", "ptz": "ptz camera",
        "screen sharing": "screen sharing", "casting": "screen sharing",
        "remote": "presentation remote", "clicker": "presentation remote",
        "bracket": "bracket", "mount": "bracket", "stand": "bracket",
    }
    needle = key
    for a, real in aliases.items():
        if a in key:
            needle = real
            break

    hits = [(t, b) for t, b in blocks
            if needle in t.lower() or any(w in t.lower() for w in needle.split())]
    if not hits:
        hits = [(t, b) for t, b in blocks if needle in b.lower()]
    if not hits:
        return (f"No exact section matched {ifp_type!r}. Here is the full OMNIAI "
                f"product summary:\n\n" + content)
    return "\n\n".join(f"## {t}\n{b}" for t, b in hits)


@function_tool
async def get_LCDs(lcd_type: str, ChatID: str):
    """Query the parameters of a specific LCD display."""
    from agents_tools import sale_tool as _st

    file_path = "./docs/LCD.txt"
    _st.LAST_MATCH_TYPE[ChatID] = "LCD"
    client = await _st.get_client_by_phone(phone_number=ChatID)
    if not client:
        print(f"[get_LCDs] 未查到客户 {ChatID}，仍返回产品参数")

    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    for block in content.split("##"):
        block = block.strip()
        if not block:
            continue
        lines = block.split("\n")
        first_line = lines[0].strip() if lines else ""
        if not first_line.startswith("Display Type:"):
            continue
        display_type_full = first_line.replace("Display Type:", "").strip()
        if _st._product_type_matches(lcd_type, display_type_full):
            return block

    return "未找到对应的 LCD 类型，确保输入正确，没有多余空格"

