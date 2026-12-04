/** AI 提醒接口（Phase 9 · Batch 1：从组件内 fetch 收敛到 API 层）。 */
import followerClient from './followerClient';

export interface AiAlertItem {
  id: number;
  phone_number: string;
  recipient: string;
  pushname: string;
  question: string;
  summary: string;
  created_at: string;
  resolved: number;
  state_follow: number;
}

export async function fetchAlerts(recipient: string, limit = 100): Promise<AiAlertItem[]> {
  const res = await followerClient.get<{ data?: AiAlertItem[] }>('/agents/alerts', {
    params: { recipient, limit },
  });
  return res.data?.data || [];
}

export async function fetchAlertSummary(phone: string): Promise<string> {
  const res = await followerClient.get<{ summary?: string }>('/agents/alerts/summary', {
    params: { phone },
  });
  return res.data?.summary || '';
}

export async function analyzeAlert(
  phone: string, alertId: number,
): Promise<{ summary?: string; issues?: string[] }> {
  const res = await followerClient.get('/agents/alerts/analyze', {
    params: { phone, alert_id: alertId },
  });
  return res.data || {};
}

export async function resolveAlert(id: number): Promise<void> {
  await followerClient.post('/agents/alerts/resolve', null, { params: { id } });
}
