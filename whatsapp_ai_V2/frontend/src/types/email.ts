export interface EmailMeta {
  id: number;
  uid: number;
  subject: string | null;
  sender: string;
  send_date: string;
  recipient_list: string | null;
  file_path: string;
  account_email?: string;
}

export interface EmailContentData {
  subject: string;
  from: string;
  to: string;
  date: string;
  body_text: string;
  body_html: string;
  attachments: { index: number; filename: string; content_type: string; size: number }[];
}

export interface EmailListResponse {
  list: EmailMeta[];
  pagination: {
    page: number; page_size: number; total: number;
    total_pages: number; has_next: boolean; has_prev: boolean;
  };
}
