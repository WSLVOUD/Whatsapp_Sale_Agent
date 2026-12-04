import { useCallback, useEffect, useRef, useState } from 'react';
import { Badge, Button, Drawer, Empty, Tag, Typography, message } from 'antd';
import { RobotOutlined, ReloadOutlined } from '@ant-design/icons';
import { useAuthStore } from '../../stores';
import { fetchAlerts as fetchAlertsApi, fetchAlertSummary, resolveAlert } from '../../api/alerts';

const { Text, Paragraph } = Typography;

interface AiAlert {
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

/**
 * AI 提醒 —— 右下角悬浮按钮
 * - 有转人工消息时显示红色数字角标
 * - 点击弹出抽屉：时间 / 客户 / 客户的问题 / 一键去回复 / AI 精简总结
 */
const AiAlertBadge: React.FC = () => {
  const { user } = useAuthStore();
  const [alerts, setAlerts] = useState<AiAlert[]>([]);
  const [open, setOpen] = useState(false);
  const [summaries, setSummaries] = useState<Record<string, string>>({});
  const [loadingSum, setLoadingSum] = useState<Record<string, boolean>>({});
  const timer = useRef<number | null>(null);

  const fetchAlerts = useCallback(async () => {
    try {
      const recipient = user?.name || '';
      setAlerts(await fetchAlertsApi(recipient, 100));
    } catch {
      /* 静默失败，不打扰业务员 */
    }
  }, [user?.name]);

  useEffect(() => {
    fetchAlerts();
    timer.current = window.setInterval(fetchAlerts, 20000);
    return () => {
      if (timer.current) window.clearInterval(timer.current);
    };
  }, [fetchAlerts]);

  const loadSummary = async (phone: string) => {
    if (summaries[phone] || loadingSum[phone]) return;
    setLoadingSum((s) => ({ ...s, [phone]: true }));
    try {
      const summary = await fetchAlertSummary(phone);
      setSummaries((s) => ({ ...s, [phone]: summary }));
    } catch {
      setSummaries((s) => ({ ...s, [phone]: '' }));
    } finally {
      setLoadingSum((s) => ({ ...s, [phone]: false }));
    }
  };

  const resolve = async (id: number) => {
    try {
      await resolveAlert(id);
      setAlerts((list) => list.filter((a) => a.id !== id));
    } catch {
      message.error('标记失败，请重试');
    }
  };

  const jump = (phone: string) => {
    window.open(
      `${window.location.protocol}//${window.location.hostname}:6003/?jump=${encodeURIComponent(phone)}`,
      '_blank',
    );
  };

  if (!user) return null;

  return (
    <>
      {/* 悬浮按钮 */}
      <Badge count={alerts.length} size="small" offset={[-6, 6]}>
        <Button
          type="primary"
          shape="circle"
          size="large"
          icon={<RobotOutlined />}
          onClick={() => {
            setOpen(true);
            fetchAlerts();
          }}
          style={{
            position: 'fixed',
            right: 28,
            bottom: 28,
            zIndex: 1200,
            width: 56,
            height: 56,
            fontSize: 24,
            boxShadow: '0 6px 18px rgba(37,99,235,.35)',
          }}
        />
      </Badge>

      <Drawer
        title={`AI 提醒 · 需要你回答（${alerts.length}）`}
        placement="right"
        width={460}
        open={open}
        onClose={() => setOpen(false)}
        extra={
          <Button size="small" icon={<ReloadOutlined />} onClick={fetchAlerts}>
            刷新
          </Button>
        }
      >
        {alerts.length === 0 ? (
          <Empty description="暂时没有需要人工处理的消息" />
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            {alerts.map((a) => (
              <div
                key={a.id}
                style={{
                  border: '1px solid #e2e8f0',
                  borderRadius: 10,
                  padding: '12px 14px',
                  background: '#fff',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    🕐 {a.created_at}
                  </Text>
                  <Tag color="blue" style={{ marginRight: 0 }}>
                    {a.pushname || a.phone_number}
                  </Tag>
                </div>

                <Paragraph
                  style={{
                    background: '#fefce8',
                    borderLeft: '3px solid #facc15',
                    padding: '6px 10px',
                    borderRadius: 4,
                    marginBottom: 10,
                    fontSize: 13,
                  }}
                >
                  {a.question || '（客户等待回复）'}
                </Paragraph>

                {summaries[a.phone_number] && (
                  <div
                    style={{
                      background: '#f8fafc',
                      border: '1px dashed #cbd5e1',
                      borderRadius: 8,
                      padding: '8px 10px',
                      marginBottom: 10,
                      fontSize: 12.5,
                      lineHeight: 1.6,
                      color: '#334155',
                    }}
                  >
                    <Text strong style={{ color: '#047857' }}>
                      ✨ AI 总结：
                    </Text>
                    <div style={{ marginTop: 4, whiteSpace: 'pre-wrap' }}>
                      {summaries[a.phone_number]}
                    </div>
                  </div>
                )}

                <div style={{ display: 'flex', gap: 8 }}>
                  <Button type="primary" size="small" onClick={() => jump(a.phone_number)}>
                    💬 去回复
                  </Button>
                  <Button
                    size="small"
                    loading={loadingSum[a.phone_number]}
                    onClick={() => loadSummary(a.phone_number)}
                  >
                    ✨ AI 总结
                  </Button>
                  <Button size="small" onClick={() => resolve(a.id)}>
                    ✓ 已处理
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </Drawer>
    </>
  );
};

export default AiAlertBadge;
