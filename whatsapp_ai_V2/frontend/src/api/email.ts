import client from './client';
import type { EmailListResponse, EmailContentData } from '../types';

export async function fetchSentEmails(page = 1, pageSize = 20, subject?: string, account?: string) {
  const params: Record<string, string | number> = { page, page_size: pageSize };
  if (subject) params.subject = subject;
  if (account) params.account = account;
  const res = await client.get('/api/email/sent', { params });
  return res.data as { code: number; data: EmailListResponse };
}

export async function fetchReceivedEmails(page = 1, pageSize = 20, subject?: string, account?: string) {
  const params: Record<string, string | number> = { page, page_size: pageSize };
  if (subject) params.subject = subject;
  if (account) params.account = account;
  const res = await client.get('/api/email/received', { params });
  return res.data as { code: number; data: EmailListResponse };
}

export async function fetchEmailAccounts() {
  const res = await client.get('/api/email/accounts');
  return res.data as { code: number; data: { accounts: string[] } };
}

export async function fetchEmailContent(filePath: string) {
  const res = await client.get('/api/email/content', { params: { file_path: filePath } });
  return res.data as { code: number; data: EmailContentData };
}

export function getEmailAttachmentUrl(filePath: string, index: number) {
  return `/api/email/attachment?file_path=${encodeURIComponent(filePath)}&index=${index}`;
}
