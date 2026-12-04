import { useState, useEffect } from 'react';
import { Modal, Spin, Typography, Descriptions, Button, Space, Tag, Empty } from 'antd';
import { PaperClipOutlined } from '@ant-design/icons';
import { fetchEmailContent, getEmailAttachmentUrl } from '../../api';
import type { EmailContentData } from '../../types';

const { Text } = Typography;

interface Props {
  open: boolean;
  filePath: string;
  onClose: () => void;
}

const EmailContentModal: React.FC<Props> = ({ open, filePath, onClose }) => {
  const [loading, setLoading] = useState(false);
  const [content, setContent] = useState<EmailContentData | null>(null);

  useEffect(() => {
    if (!open || !filePath) return;
    setLoading(true);
    setContent(null);
    fetchEmailContent(filePath)
      .then((res) => { if (res.code === 200) setContent(res.data); })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [open, filePath]);

  return (
    <Modal
      title={content?.subject || '邮件详情'}
      open={open}
      onCancel={onClose}
      footer={<Button onClick={onClose}>关闭</Button>}
      width={860}
      destroyOnClose
    >
      {loading ? (
        <div style={{ textAlign: 'center', padding: 40 }}><Spin /></div>
      ) : content ? (
        <div>
          <Descriptions column={2} size="small" bordered style={{ marginBottom: 16 }}>
            <Descriptions.Item label="发件人">{content.from}</Descriptions.Item>
            <Descriptions.Item label="收件人">{content.to}</Descriptions.Item>
            <Descriptions.Item label="日期">{content.date}</Descriptions.Item>
            <Descriptions.Item label="附件">
              {content.attachments.length > 0 ? (
                <Space wrap>
                  {content.attachments.map((a) => (
                    <a key={a.index} href={getEmailAttachmentUrl(filePath, a.index)} download={a.filename}>
                      <Tag icon={<PaperClipOutlined />} color="blue">{a.filename}</Tag>
                    </a>
                  ))}
                </Space>
              ) : (
                <Text type="secondary">无</Text>
              )}
            </Descriptions.Item>
          </Descriptions>

          <div
            style={{
              background: '#fff', border: '1px solid #e2e8f0', borderRadius: 6,
              padding: '16px 20px', maxHeight: 420, overflow: 'auto',
            }}
          >
            {content.body_html ? (
              <div dangerouslySetInnerHTML={{ __html: content.body_html }} />
            ) : (
              <pre style={{ whiteSpace: 'pre-wrap', fontFamily: 'inherit', fontSize: 13, lineHeight: 1.8, margin: 0 }}>
                {content.body_text || '(无正文)'}
              </pre>
            )}
          </div>
        </div>
      ) : (
        <Empty description="无法加载邮件内容" />
      )}
    </Modal>
  );
};

export default EmailContentModal;
