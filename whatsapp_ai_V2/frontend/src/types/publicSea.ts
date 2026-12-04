/** 公海客户以往负责人对接记录 */
export interface HighSeasRecord {
  id: number;
  phone_number: string;
  time: string;
  recipient: string;
}

/** 单条聊天消息 */
export interface ChatMessage {
  id: string;
  phone_number: string;
  chat: string;
  role: string;
  time: string;
  recipient: string;
}

/** 聊天记录响应 */
export interface ChatHistoryResponse {
  status: string;
  conversation_id: string;
  messages: ChatMessage[];
  total: number;
}

/** 捞起客户请求（state=1 表示捞起后进入「激活客户」） */
export interface ClaimCustomerRequest {
  phone: string;
  state: number;
  recipient: string;
}

/** 邮件历史记录 */
export interface EmailRecord {
  id: number;
  uid: number;
  subject: string;
  sender: string;
  send_date: string;
  recipient_list: string;
  file_path: string;
  /** sent = 我们发出；received = 客户发来 */
  direction?: 'sent' | 'received';
}

/** 邮件历史列表响应 */
export interface EmailHistoryResponse {
  code: number;
  message: string;
  data: EmailRecord[];
  total: number;
}

/** 邮件附件 */
export interface EmailAttachment {
  index: number;
  filename: string;
  content_type: string;
  size: number;
}

/** 邮件详情（解析后的 .eml 内容） */
export interface EmailContent {
  subject: string;
  from: string;
  to: string;
  date: string;
  body_text: string;
  body_html: string;
  attachments: EmailAttachment[];
}

/** 邮件详情响应 */
export interface EmailContentResponse {
  code: number;
  data: EmailContent;
}
