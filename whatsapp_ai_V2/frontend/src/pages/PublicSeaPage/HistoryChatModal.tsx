import { useState } from 'react';
import { Modal, Table, Button, Spin, Empty, Typography, message, Tabs, Space, Image } from 'antd';
import {
  ArrowLeftOutlined, UserOutlined, CustomerServiceOutlined,
  FileOutlined, LinkOutlined, MailOutlined, DownloadOutlined, WhatsAppOutlined,
} from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import type { HighSeasRecord, ChatMessage, EmailRecord, EmailContent } from '../../types';
import {
  getHighSeasHistory, getChatHistory, getEmailHistory, getEmailContent, getAttachmentUrl,
} from '../../api';
import apiClient from '../../api/client';
import styles from './styles.module.css';

const { Text, Paragraph } = Typography;

/** 多媒体 URL 匹配关键字 */
const MEDIA_KEYWORD = 'ultramsgmedia';

/** 检查文本是否为多媒体 URL */
const isMediaUrl = (text: string): boolean =>
  /^https?:\/\//.test(text.trim()) && text.includes(MEDIA_KEYWORD);

/** 从文本中提取所有 URL */
const extractUrls = (text: string): string[] =>
  text.match(/https?:\/\/[^\s]+/g) ?? [];

/**
 * 多媒体气泡内容组件
 */
const MediaBubble: React.FC<{ url: string }> = ({ url }) => {
  const [error, setError] = useState(false);

  if (error) {
    return (
      <a
        href={url}
        target="_blank"
        rel="noopener noreferrer"
        style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: '#4f6ef7' }}
      >
        <FileOutlined />
        发送了视频/文件 点击查看
        <LinkOutlined style={{ fontSize: 11 }} />
      </a>
    );
  }

  return (
    <Image
      src={url}
      alt="多媒体"
      style={{ maxWidth: 280, maxHeight: 320, borderRadius: 6, cursor: 'pointer' }}
      onError={() => setError(true)}
      preview={{ mask: '点击放大' }}
      fallback=""
    />
  );
};

/**
 * 聊天内容渲染
 */
const ChatContent: React.FC<{ text: string }> = ({ text }) => {
  const urls = extractUrls(text);

  if (urls.length === 0) {
    return <div className={styles.bubbleText}>{text}</div>;
  }

  if (urls.length === 1 && isMediaUrl(text)) {
    return (
      <div className={styles.bubbleText}>
        <MediaBubble url={urls[0].trim()} />
      </div>
    );
  }

  let remaining = text;
  const parts: React.ReactNode[] = [];
  let idx = 0;

  for (const url of urls) {
    const pos = remaining.indexOf(url);
    if (pos > 0) {
      parts.push(<span key={`t-${idx}`}>{remaining.slice(0, pos)}</span>);
      idx++;
    }
    if (url.includes(MEDIA_KEYWORD)) {
      parts.push(<MediaBubble key={`m-${idx}`} url={url} />);
    } else {
      parts.push(<a key={`l-${idx}`} href={url} target="_blank" rel="noopener noreferrer">{url}</a>);
    }
    idx++;
    remaining = remaining.slice(pos + url.length);
  }

  if (remaining.trim()) {
    parts.push(<span key={`t-${idx}`}>{remaining}</span>);
  }

  return <div className={styles.bubbleText}>{parts}</div>;
};

// ==================== 组件 Props ====================

interface HistoryChatModalProps {
  open: boolean;
  phone: string;
  email: string | null;
  onClose: () => void;
}

// ==================== WhatsApp 聊天子面板 ====================

const WhatsAppPanel: React.FC<{ phone: string }> = ({ phone }) => {
  const [records, setRecords] = useState<HighSeasRecord[]>([]);
  const [loadingRecords, setLoadingRecords] = useState(false);
  const [fetched, setFetched] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loadingChat, setLoadingChat] = useState(false);
  const [viewingRecipient, setViewingRecipient] = useState<string | null>(null);

  if (!fetched) {
    setFetched(true);
    (async () => {
      setLoadingRecords(true);
      try {
        const data = await getHighSeasHistory(phone);
        setRecords(data);
        if (data.length === 0) message.info('暂无 WhatsApp 对接历史');
      } catch { setRecords([]); }
      finally { setLoadingRecords(false); }
    })();
  }

  const handleViewChat = async (record: HighSeasRecord) => {
    setViewingRecipient(record.recipient);
    setLoadingChat(true);
    try {
      const res = await getChatHistory(`${phone}+${record.recipient}`);
      setMessages(res.messages ?? []);
      if (!res.messages?.length) message.info('该会话暂无聊天记录');
    } catch { setMessages([]); }
    finally { setLoadingChat(false); }
  };

  const fmtTime = (t: string) => t?.replace('T', ' ').slice(0, 19) ?? '';
  const isSales = (role: string) => role !== 'user';

  // ---- 历史列表列 ----
  const columns: ColumnsType<HighSeasRecord> = [
    { key: 'recipient', dataIndex: 'recipient', title: '负责人', width: 140, ellipsis: true },
    { key: 'time', dataIndex: 'time', title: '对接时间', width: 180,
      render: (v: string) => v?.replace('T', ' ').slice(0, 19) ?? '-' },
    { key: 'action', title: '操作', width: 100,
      render: (_: unknown, record: HighSeasRecord) => (
        <Button type="link" size="small" onClick={() => handleViewChat(record)}>查看聊天</Button>
      ),
    },
  ];

  // ---- 列表视图 ----
  if (!viewingRecipient) {
    return (
      <Table<HighSeasRecord>
        rowKey="id" columns={columns} dataSource={records}
        loading={loadingRecords} size="small" pagination={false} scroll={{ y: 360 }}
        locale={{ emptyText: loadingRecords ? '加载中…' : '暂无 WhatsApp 对接历史' }}
      />
    );
  }

  // ---- 聊天视图 ----
  return (
    <div>
      <Button type="text" icon={<ArrowLeftOutlined />} onClick={() => { setViewingRecipient(null); setMessages([]); }}
        style={{ marginBottom: 12, padding: 0 }}>
        返回列表
      </Button>
      <span style={{ marginLeft: 8, color: '#64748b' }}>与 {viewingRecipient} 的聊天记录</span>

      {loadingChat ? (
        <div style={{ textAlign: 'center', padding: 60 }}><Spin tip="加载聊天记录…" /></div>
      ) : messages.length === 0 ? (
        <Empty description="暂无聊天记录" style={{ padding: 40 }} />
      ) : (
        <div className={styles.chatArea}>
          {messages.map((msg) => (
            // 客户在左、业务在右（客户发的 role='user'）
            <div key={msg.id} className={isSales(msg.role) ? styles.chatRowRight : styles.chatRowLeft}>
              <div className={styles.chatAvatar}>
                {isSales(msg.role) ? <CustomerServiceOutlined /> : <UserOutlined />}
              </div>
              <div className={isSales(msg.role) ? styles.bubbleRight : styles.bubbleLeft}>
                <div className={styles.bubbleSender}>
                  {/* 归属为空时不能拿 role 冒充业务员名（会显示 ai/assistant） */}
                  {isSales(msg.role) ? (msg.recipient || '未知业务员') : '客户'}
                  <Text type="secondary" style={{ fontSize: 11, marginLeft: 8 }}>{fmtTime(msg.time)}</Text>
                </div>
                <ChatContent text={msg.chat} />
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

// ==================== 邮件子面板 ====================

const EmailPanel: React.FC<{ email: string | null }> = ({ email }) => {
  const [records, setRecords] = useState<EmailRecord[]>([]);
  const [loadingRecords, setLoadingRecords] = useState(false);
  const [fetched, setFetched] = useState(false);
  const [content, setContent] = useState<EmailContent | null>(null);
  const [loadingContent, setLoadingContent] = useState(false);
  const [viewingSubject, setViewingSubject] = useState<string | null>(null);
  const [viewingFilePath, setViewingFilePath] = useState<string>('');

  if (!fetched) {
    setFetched(true);
    if (!email) {
      setRecords([]);
    } else {
      (async () => {
        setLoadingRecords(true);
        try {
          const res = await getEmailHistory(email);
          setRecords(res.data ?? []);
          if (!res.data?.length) message.info('暂无邮件联系记录');
        } catch { setRecords([]); }
        finally { setLoadingRecords(false); }
      })();
    }
  }

  const handleViewEmail = async (record: EmailRecord) => {
    setViewingSubject(record.subject);
    setViewingFilePath(record.file_path);
    setLoadingContent(true);
    try {
      const res = await getEmailContent(record.file_path);
      setContent(res.data);
    } catch {
      message.error('加载邮件内容失败');
      setContent(null);
    } finally {
      setLoadingContent(false);
    }
  };

  /** 拉取附件 blob（携带 auth token） */
  const fetchAttachmentBlob = async (filePath: string, index: number): Promise<{ blob: Blob; contentType: string } | null> => {
    try {
      const url = getAttachmentUrl(filePath, index);
      const res = await apiClient.get(url, { responseType: 'blob', silent: true } as any);
      const contentType = String(res.headers['content-type'] || 'application/octet-stream');
      return { blob: new Blob([res.data], { type: contentType }), contentType };
    } catch {
      return null;
    }
  };

  /** 可直接浏览器预览的 MIME 类型 */
  const isPreviewable = (contentType: string): boolean =>
    contentType === 'application/pdf' || contentType.startsWith('image/');

  /** 预览附件：PDF/图片新标签页直接渲染；其他格式提示用下载 */
  const handlePreviewAttachment = async (filePath: string, index: number, _filename: string) => {
    const result = await fetchAttachmentBlob(filePath, index);
    if (!result) {
      message.error('加载附件失败');
      return;
    }
    if (!isPreviewable(result.contentType)) {
      message.info('该格式不支持在线预览，请使用"下载"功能');
      return;
    }
    const objectUrl = URL.createObjectURL(result.blob);
    const w = window.open(objectUrl, '_blank');
    // 如果浏览器拦截了新窗口，直接在当前页打开
    if (!w) {
      window.location.href = objectUrl;
    }
    setTimeout(() => URL.revokeObjectURL(objectUrl), 60000);
  };

  /** 下载附件 */
  const handleDownloadAttachment = async (filePath: string, index: number, filename: string) => {
    const result = await fetchAttachmentBlob(filePath, index);
    if (!result) {
      message.error('下载附件失败，请重试');
      return;
    }
    const objectUrl = URL.createObjectURL(result.blob);
    const a = document.createElement('a');
    a.href = objectUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(objectUrl);
  };

  const fmtDate = (d: string) => d?.replace('T', ' ').slice(0, 19) ?? '';

  // ---- 邮件列表列 ----
  // 邮件往来分两个方向：📤 发（我们发出）/ 📥 收（客户发来）
  const columns: ColumnsType<EmailRecord> = [
    {
      key: 'direction', title: '方向', width: 70,
      render: (_: unknown, r: EmailRecord) => (
        r.direction === 'received'
          ? <span style={{ color: '#0f766e' }}>📥 收</span>
          : <span style={{ color: '#1d4ed8' }}>📤 发</span>
      ),
    },
    { key: 'sender', dataIndex: 'sender', title: '发件人', width: 180, ellipsis: true },
    { key: 'subject', dataIndex: 'subject', title: '主题', ellipsis: true,
      render: (v: string) => <span style={{ fontWeight: 500 }}>{v}</span> },
    { key: 'send_date', dataIndex: 'send_date', title: '时间', width: 150,
      render: (v: string) => fmtDate(v) },
    { key: 'action', title: '操作', width: 70,
      render: (_: unknown, record: EmailRecord) => (
        <Button type="link" size="small" onClick={() => handleViewEmail(record)}>查看</Button>
      ),
    },
  ];

  // ---- 无邮箱 ----
  if (!email) {
    return <Empty description="该客户未登记邮箱，无法查询邮件记录" style={{ padding: 40 }} />;
  }

  // ---- 列表视图 ----
  if (!viewingSubject) {
    return (
      <Table<EmailRecord>
        rowKey="id" columns={columns} dataSource={records}
        loading={loadingRecords} size="small" pagination={false} scroll={{ y: 360 }}
        locale={{ emptyText: loadingRecords ? '加载中…' : '暂无邮件联系记录' }}
      />
    );
  }

  // ---- 邮件详情视图 ----
  return (
    <div>
      <Button type="text" icon={<ArrowLeftOutlined />}
        onClick={() => { setViewingSubject(null); setViewingFilePath(''); setContent(null); }}
        style={{ marginBottom: 12, padding: 0 }}>
        返回列表
      </Button>

      {loadingContent ? (
        <div style={{ textAlign: 'center', padding: 60 }}><Spin tip="加载邮件内容…" /></div>
      ) : !content ? (
        <Empty description="无法加载邮件内容" style={{ padding: 40 }} />
      ) : (
        <div className={styles.emailDetail}>
          {/* 邮件元信息 */}
          <div className={styles.emailMeta}>
            <h3 style={{ margin: '0 0 12px', fontSize: 16 }}>{content.subject}</h3>
            <Space direction="vertical" size={4} style={{ width: '100%' }}>
              <Text><Text strong>发件人：</Text>{content.from}</Text>
              <Text><Text strong>收件人：</Text>{content.to}</Text>
              <Text type="secondary">{fmtDate(content.date)}</Text>
            </Space>
          </div>

          {/* 附件 */}
          {content.attachments.length > 0 && (
            <div className={styles.attachments}>
              <Text strong style={{ marginBottom: 8, display: 'block' }}>
                <FileOutlined /> 附件 ({content.attachments.length})
              </Text>
              {content.attachments.map((att) => (
                <div key={att.index} style={{
                  display: 'flex', alignItems: 'center', gap: 8,
                  padding: '6px 10px', background: '#fff', borderRadius: 6,
                  border: '1px solid #dbeafe', marginBottom: 6,
                }}>
                  <span style={{ flex: 1, fontSize: 13, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    <FileOutlined style={{ marginRight: 6, color: '#4f6ef7' }} />
                    {att.filename}
                    <Text type="secondary" style={{ marginLeft: 6, fontSize: 11 }}>{(att.size / 1024).toFixed(1)} KB</Text>
                  </span>
                  <Button size="small" type="link"
                    onClick={() => handlePreviewAttachment(viewingFilePath, att.index, att.filename)}>
                    预览
                  </Button>
                  <Button size="small" type="link" icon={<DownloadOutlined />}
                    onClick={() => handleDownloadAttachment(viewingFilePath, att.index, att.filename)}>
                    下载
                  </Button>
                </div>
              ))}
            </div>
          )}

          {/* 正文 */}
          <div className={styles.emailBody}>
            {content.body_html ? (
              <div dangerouslySetInnerHTML={{ __html: content.body_html }} />
            ) : (
              <Paragraph style={{ whiteSpace: 'pre-wrap' }}>{content.body_text}</Paragraph>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

// ==================== 主模态框 ====================

/**
 * 公海客户对接历史 + 聊天 / 邮件模态框
 * 两个 Tab：WhatsApp 对接历史 | 邮件联系历史
 */
const HistoryChatModal: React.FC<HistoryChatModalProps> = ({ open, phone, email, onClose }) => {
  const [activeTab, setActiveTab] = useState<string>('whatsapp');

  const handleClose = () => {
    setActiveTab('whatsapp');
    onClose();
  };

  return (
    <Modal
      title="对接历史"
      open={open}
      onCancel={handleClose}
      width={activeTab === 'whatsapp' ? 640 : 720}
      footer={<Button onClick={handleClose}>关闭</Button>}
      destroyOnClose
    >
      <Tabs
        activeKey={activeTab}
        onChange={setActiveTab}
        items={[
          {
            key: 'whatsapp',
            label: <span><WhatsAppOutlined /> WhatsApp 对接</span>,
            children: <WhatsAppPanel phone={phone} />,
          },
          {
            key: 'email',
            label: <span><MailOutlined /> 邮件联系</span>,
            children: <EmailPanel email={email} />,
          },
        ]}
      />
    </Modal>
  );
};

export default HistoryChatModal;
