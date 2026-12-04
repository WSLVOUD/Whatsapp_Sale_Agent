"""发送 PDF 给客户（兼容入口）。

Phase 21 §8.3 整改后的行为：

* **import 本模块不会发送任何消息**（旧版本在模块底部直接向真实客户号码发送）；
* 不再硬编码 UltraMsg Token / instance，凭证由
  ``common_func.ultramsg_provider`` 从环境变量读取；
* 真实 Provider 调用统一经过 Provider 适配器与 Phase 18 发送 Gate；
* 缺少凭证或 Gate 拒绝时返回结构化失败结果，不发 HTTP。

返回格式与 ``send_video`` 一致（见该模块 docstring）。旧实现返回
``response.text``（str），原文保留在 ``response`` 字段。
"""
from __future__ import annotations

from common_func.ultramsg_provider import send_media


def send_pdf(pdf_url: str, to: str, filename: str = "hello.pdf",
             account_name: str = "") -> dict:
    """发送 PDF 给客户。

    参数:
        pdf_url: PDF 公网地址
        to: 客户 WhatsApp 号码
        filename: 客户侧显示的文件名（旧实现固定 ``hello.pdf``）
        account_name: 可选，指定业务员账号
    """
    return send_media("document", to=to, media_url=pdf_url,
                      filename=filename, account_name=account_name or None)
