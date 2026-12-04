"""Phase 28 · 消息发送端口。

业务模块依赖此端口，而不是直接依赖 wa_send/Provider。
当前实现保持原有 wa_send 行为（含 send_guard）。
"""
from __future__ import annotations


class MessagePort:
    def send_text(self, recipient: str, phone: str, text: str,
                  action_id: str = ""):
        if action_id:
            return self.send_text_detailed(recipient, phone, text,
                                           action_id=action_id)
        from wa_send import send_whatsapp_text
        return send_whatsapp_text(recipient, phone, text)

    def send_text_detailed(self, recipient: str, phone: str, text: str,
                           quoted_msg_id: str = "", action_id: str = ""):
        from wa_send import send_whatsapp_text_detailed
        return send_whatsapp_text_detailed(
            recipient, phone, text, quoted_msg_id, action_id)


def send_text(recipient: str, phone: str, text: str, action_id: str = ""):
    return MessagePort().send_text(recipient, phone, text, action_id)


def send_text_detailed(recipient: str, phone: str, text: str,
                       quoted_msg_id: str = "", action_id: str = ""):
    return MessagePort().send_text_detailed(
        recipient, phone, text, quoted_msg_id, action_id)
