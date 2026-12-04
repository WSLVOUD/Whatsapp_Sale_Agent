"""Phase 29/31：Tool 组合根。

具体 tool 只在此注册；Agent 定义通过 ToolPort 获取，不直接 import 实现。
Phase 31：注册表由 Runtime Container（dependencies.get_tool_port）持有，
本模块只提供注册函数，不再持有模块级单例。
"""
from __future__ import annotations

from agents_tools.skill_customer import analyze_customer_tool, get_playbook_tool
from agents_tools.sale_tool import (
    update_info, text2img, hand_off, read_maintance, get_controller,
    search_company, send_case_video, get_LEDs, get_LCDs, send_brochure,
    send_testimonial_video, get_ifp, send_ifp_pdf,
)

TOOLS = {
    "analyze_customer_tool": analyze_customer_tool,
    "get_playbook_tool": get_playbook_tool,
    "update_info": update_info,
    "text2img": text2img,
    "hand_off": hand_off,
    "read_maintance": read_maintance,
    "get_controller": get_controller,
    "search_company": search_company,
    "send_case_video": send_case_video,
    "get_LEDs": get_LEDs,
    "get_LCDs": get_LCDs,
    "send_brochure": send_brochure,
    "send_testimonial_video": send_testimonial_video,
    "get_ifp": get_ifp,
    "send_ifp_pdf": send_ifp_pdf,
}


def register_tools(port) -> None:
    for name, tool in TOOLS.items():
        if tool is not None:
            port.register(name, tool)


def _port_with_tools():
    """取容器中的 ToolPort；空表时注册（reset 后可重建）。"""
    from agent_runtime.container import get_tool_port
    port = get_tool_port()
    if not port.names():
        register_tools(port)
    return port


def get_tools(*names: str, port=None):
    """按名称取工具。

    Phase 34.7：支持显式注入 `port`，新代码不再必须依赖全局容器；
    不传时保留旧的容器回退，兼容模块级 `tools=get_tools(...)` 的既有写法。
    """
    resolved = port if port is not None else _port_with_tools()
    return [resolved.get(n) for n in names]
