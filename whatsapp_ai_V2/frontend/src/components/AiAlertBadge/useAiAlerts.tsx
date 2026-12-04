import { useCallback, useEffect, useMemo, useState } from 'react';
import { Button, Drawer, Empty, Spin, Tag, Typography, message } from 'antd';
import { RobotOutlined } from '@ant-design/icons';
import { useAuthStore } from '../../stores';
import { fetchAlerts, analyzeAlert, resolveAlert } from '../../api/alerts';

const { Text } = Typography;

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

let cache: AiAlertItem[] = [];
let listeners: Array<(v: AiAlertItem[]) => void> = [];

/** 全局单例：拉取所有提醒（别处可直接用 useAiAlerts() 读） */
export function useAiAlerts() {
  const user = useAuthStore((s) => s.user);
  const [alerts, setAlerts] = useState<AiAlertItem[]>(cache);

  const refresh = useCallback(async () => {
    try {
      const recipient = user?.name || '';
      cache = await fetchAlerts(recipient, 100);
      listeners.forEach((fn) => fn(cache));
    } catch {
      /* 静默 */
    }
  }, [user?.name]);

  useEffect(() => {
    const fn = (v: AiAlertItem[]) => setAlerts(v);
    listeners.push(fn);
    if (!cache.length) refresh();
    const t = window.setInterval(refresh, 20000);
    return () => {
      listeners = listeners.filter((x) => x !== fn);
      window.clearInterval(t);
    };
  }, [refresh]);

  return { alerts, refresh };
}

/** 每个客户的待处理提醒数量 */
export function useAlertCountByPhone() {
  const { alerts } = useAiAlerts();
  return useMemo(() => {
    const m: Record<string, number> = {};
    alerts.forEach((a) => {
      m[a.phone_number] = (m[a.phone_number] || 0) + 1;
    });
    return m;
  }, [alerts]);
}

interface Props {
  phone: string;
  pushname?: string;
  open: boolean;
  onClose: () => void;
}

/**
 * 单个客户的 AI 提醒悬浮框（约 1/4 屏幕）
 * - 顶部：客户与 AI 聊天的整体总结
 * - 下面：需要人工介入的问题清单
 */
export const AiAlertPanel: React.FC<Props> = ({ phone, pushname, open, onClose }) => {
  const [loading, setLoading] = useState(false);
  const [summary, setSummary] = useState('');
  const [issues, setIssues] = useState<string[]>([]);
  const { alerts, refresh } = useAiAlerts();

  const mine = alerts.filter((a) => a.phone_number === phone);

  useEffect(() => {
    if (!open || !phone) return;
    let cancelled = false;
    setLoading(true);
    setSummary('');
    setIssues([]);
    analyzeAlert(phone, mine[0]?.id || 0)
      .then((d) => {
        if (cancelled) return;
        setSummary(d.summary || '');
        setIssues(d.issues || []);
      })
      .catch(() => {
        if (!cancelled) setSummary('（分析失败，请重试）');
      })
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, phone]);

  const resolveAll = async () => {
    try {
      await Promise.all(mine.map((a) => resolveAlert(a.id)));
      await refresh();
      message.success('已标记处理');
      onClose();
    } catch {
      message.error('操作失败，请重试');
    }
  };

  return (
    <Drawer
      title={
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <RobotOutlined style={{ color: '#2563eb' }} />
          <span>AI 提醒 · {pushname || phone}</span>
          <Tag color="red">{mine.length} 条待处理</Tag>
        </div>
      }
      placement="right"
      width={Math.min(520, Math.round(window.innerWidth / 4) + 240)}
      open={open}
      onClose={onClose}
      extra={
        mine.length > 0 ? (
          <Button size="small" type="primary" onClick={resolveAll}>
            ✓ 全部已处理
          </Button>
        ) : null
      }
    >
      {loading ? (
        <div style={{ textAlign: 'center', padding: 40 }}>
          <Spin tip="AI 正在分析这个客户的对话…" />
        </div>
      ) : (
        <>
          {/* 顶部：聊天总结 */}
          <div
            style={{
              background: 'linear-gradient(135deg,#eff6ff,#f0fdf4)',
              border: '1px solid #dbeafe',
              borderRadius: 10,
              padding: '12px 14px',
              marginBottom: 16,
            }}
          >
            <Text strong style={{ color: '#1d4ed8' }}>
              📋 这个客户与 AI 的聊天总结
            </Text>
            <div style={{ marginTop: 8, fontSize: 13.5, lineHeight: 1.7, color: '#1e293b', whiteSpace: 'pre-wrap' }}>
              {summary || '（暂无总结）'}
            </div>
          </div>

          {/* 下面：需要人工回答的问题 */}
          <div style={{ marginBottom: 8 }}>
            <Text strong style={{ color: '#b45309' }}>
              ⚠️ 需要你回答的问题（{issues.length}）
            </Text>
          </div>

          {issues.length === 0 ? (
            <Empty description="没有需要人工介入的问题" />
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {issues.map((it, i) => (
                <div
                  key={i}
                  style={{
                    background: '#fffbeb',
                    borderLeft: '3px solid #f59e0b',
                    borderRadius: 6,
                    padding: '10px 12px',
                    fontSize: 13.5,
                    lineHeight: 1.6,
                    color: '#78350f',
                  }}
                >
                  {i + 1}. {it}
                </div>
              ))}
            </div>
          )}

          {mine.length > 0 && (
            <div style={{ marginTop: 18, fontSize: 12, color: '#94a3b8' }}>
              最近一条提醒：{mine[0].created_at}
            </div>
          )}
        </>
      )}
    </Drawer>
  );
};
