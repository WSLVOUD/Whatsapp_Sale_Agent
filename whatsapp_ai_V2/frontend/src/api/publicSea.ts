import client from './client';
import { FOLLOWER_BASE } from './config';
import type { HighSeasRecord, ChatHistoryResponse, EmailHistoryResponse, EmailContentResponse } from '../types';

/**
 * 捞起客户 —— 将公海客户转为自己负责
 * POST /follower/customer
 *
 * state 固定传 1（激活客户）：捞起后客户要直接出现在「激活客户」列表。
 * 6003 服务端也会把「公海 → 非公海」的请求统一归一为 1 作为兜底。
 */
export async function claimCustomer(
  phone: string,
  state: number,
  recipient: string,
): Promise<{ state: string; response: string }> {
  const res = await client.post<{ state: string; response: string }>(`${FOLLOWER_BASE}/follower/customer`, {
    phone,
    state,
    recipient,
  });
  return res.data;
}

/**
 * 获取某个客户的「对接历史」：历次负责人 + 最后对接时间 + 消息条数
 * GET /follower/contact_history?phone=xxx
 *
 * 注意：以前这里用的是 /follower/highseas（公海客户接口），
 * 非公海客户永远返回空 → 「对接历史」一直是「暂无」。
 */
export async function getHighSeasHistory(phone: string): Promise<HighSeasRecord[]> {
  try {
    const res = await client.get<HighSeasRecord[]>(`${FOLLOWER_BASE}/follower/contact_history`, {
      params: { phone },
      silent: true,
    } as Parameters<typeof client.get>[1]);
    return Array.isArray(res.data) ? res.data : [];
  } catch {
    return [];
  }
}

/**
 * 获取指定会话的聊天记录
 * GET /db/all_chat?conversation_id=xxx
 * 无记录时同样使用 silent 模式。
 */
export async function getChatHistory(
  conversationId: string,
): Promise<ChatHistoryResponse> {
  try {
    const res = await client.get<ChatHistoryResponse>('/db/all_chat', {
      params: { conversation_id: conversationId },
      silent: true,
    } as Parameters<typeof client.get>[1]);
    return res.data;
  } catch {
    return {
      status: 'success',
      conversation_id: conversationId,
      messages: [],
      total: 0,
    };
  }
}

/**
 * 获取客户的邮件历史列表（发出去的 + 收回来的）
 * GET /inquiry/emails_history?customer_email=xxx
 */
export async function getEmailHistory(email: string): Promise<EmailHistoryResponse> {
  try {
    const res = await client.get<EmailHistoryResponse>('/inquiry/emails_history', {
      params: { customer_email: email },
      silent: true,
    } as Parameters<typeof client.get>[1]);
    return res.data;
  } catch {
    return { code: 200, message: '', data: [], total: 0 };
  }
}

/**
 * 获取 .eml 邮件解析内容
 * GET /inquiry/email_content?file_path=xxx
 */
export async function getEmailContent(filePath: string): Promise<EmailContentResponse> {
  const res = await client.get<EmailContentResponse>('/inquiry/email_content', {
    params: { file_path: filePath },
    silent: true,
  } as Parameters<typeof client.get>[1]);
  return res.data;
}

/**
 * 获取附件下载 URL
 */
export function getAttachmentUrl(filePath: string, index: number): string {
  return `/inquiry/email_attachment?file_path=${encodeURIComponent(filePath)}&index=${index}`;
}
