import { useState, useEffect } from 'react';
import { Modal, Form, Input, Button, Space, Descriptions, message, Divider, Tag, Typography } from 'antd';
import { EditOutlined, CloseOutlined, SaveOutlined, HistoryOutlined } from '@ant-design/icons';
import type { Customer, CustomerUpdateData } from '../../types';
import { useAuthStore } from '../../stores';
import { fetchOwnerSummary, type OwnerSummary } from '../../api/customer';
import styles from './styles.module.css';


interface CustomerDetailModalProps {
  customer: Customer | null;
  open: boolean;
  onClose: () => void;
  onUpdate: (id: number, data: CustomerUpdateData) => Promise<{ status: string; message: string; updated: boolean }>;
  onViewHistory: (phone: string, email: string | null) => void;
}

/** 去掉 WhatsApp 后缀 */
const stripSuffix = (phone: string) => phone.replace(/@c\.us$/, '');

/** 获取最近跟进时间 */
const getLatestTime = (c: Customer) => c.sales_time || c.customer_time || '-';

/**
 * 客户详情 / 编辑模态框
 * 默认只读模式，点击"编辑"切换为可编辑模式。
 * 非管理员账号：编辑时负责人字段锁定为自己的姓名。
 */
const CustomerDetailModal: React.FC<CustomerDetailModalProps> = ({
  customer,
  open,
  onClose,
  onUpdate,
  onViewHistory,
}) => {
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [ownerInfo, setOwnerInfo] = useState<OwnerSummary | null>(null);
  const [ownerState, setOwnerState] = useState<'idle' | 'loading' | 'error'>('idle');
  const [form] = Form.useForm<CustomerUpdateData>();
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === 'admin';

  // Phase 3 · Task 3.16：负责人只读展示。
  // 只读接口失败时显示“暂不可用”，绝不回退成猜测值；不影响列表、筛选、分配与 AI 操作。
  const phoneNumber = customer?.phone_number ?? '';
  useEffect(() => {
    let cancelled = false;
    if (!open || !phoneNumber) {
      setOwnerInfo(null);
      setOwnerState('idle');
      return;
    }
    setOwnerState('loading');
    fetchOwnerSummary(phoneNumber)
      .then((data) => {
        if (cancelled) return;
        setOwnerInfo(data);
        setOwnerState('idle');
      })
      .catch(() => {
        if (cancelled) return;
        setOwnerInfo(null);
        setOwnerState('error');
      });
    return () => {
      cancelled = true;
    };
  }, [open, phoneNumber]);

  // 打开/切换客户时重置编辑状态并回填数据
  useEffect(() => {
    if (customer) {
      setEditing(false);
      form.setFieldsValue({
        pushname: customer.pushname ?? '',
        recipient: customer.recipient ?? '',
        country: customer.country ?? '',
        company: customer.company ?? '',
        email: customer.email ?? '',
        source: customer.source ?? '',
        product: customer.product ?? '',
        follow_lable: customer.follow_lable ?? '',
        star_rating: customer.star_rating ?? '',
        remarks: customer.remarks ?? '',
        user_info: customer.user_info ?? '',
        project_info: customer.project_info ?? '',
      });
    }
  }, [customer, form]);

  const handleSave = async () => {
    if (!customer) return;
    try {
      const values = await form.validateFields();
      setSaving(true);
      const result = await onUpdate(customer.id, values);
      if (result.updated) {
        message.success('更新成功');
        setEditing(false);
      } else {
        message.info(result.message || '没有字段被更新');
      }
    } catch {
      // 表单校验失败
    } finally {
      setSaving(false);
    }
  };

  const handleCancel = () => {
    setEditing(false);
    onClose();
  };

  if (!customer) return null;

  return (
    <Modal
      title={editing ? '编辑客户信息' : '客户详情'}
      open={open}
      onCancel={handleCancel}
      width={680}
      footer={
        editing ? (
          <Space>
            <Button onClick={() => setEditing(false)} icon={<CloseOutlined />}>取消编辑</Button>
            <Button type="primary" loading={saving} onClick={handleSave} icon={<SaveOutlined />}>
              保存更改
            </Button>
          </Space>
        ) : (
          <Space>
            <Button icon={<HistoryOutlined />} onClick={() => onViewHistory(customer.phone_number, customer.email)}>
              对接历史
            </Button>
            <Button onClick={handleCancel}>关闭</Button>
            <Button type="primary" onClick={() => setEditing(true)} icon={<EditOutlined />}>
              编辑
            </Button>
          </Space>
        )
      }
      destroyOnClose
    >
      {/* 只读信息区 */}
      <Descriptions column={2} size="small" bordered className={styles.readonly}>
        <Descriptions.Item label="WhatsApp">
          {stripSuffix(customer.phone_number)}
        </Descriptions.Item>
        <Descriptions.Item label="最近跟进时间">
          {getLatestTime(customer)}
        </Descriptions.Item>
      </Descriptions>

      <Divider style={{ margin: '16px 0' }} />

      {/* 负责人 / AI 状态：只读展示（Phase 3） */}
      <Descriptions column={2} size="small" bordered className={styles.readonly}>
        <Descriptions.Item label="当前负责人">
          {ownerState === 'loading' ? (
            <Typography.Text type="secondary">加载中…</Typography.Text>
          ) : ownerState === 'error' || !ownerInfo || !ownerInfo.ok ? (
            <Typography.Text type="secondary">暂不可用</Typography.Text>
          ) : ownerInfo.owner_ambiguous ? (
            <Space size={4} wrap>
              <Tag color="orange">待确认</Tag>
              <Typography.Text type="secondary">
                {ownerInfo.owners.length > 1
                  ? `${ownerInfo.owners.length} 位负责人`
                  : '负责人不唯一'}
              </Typography.Text>
            </Space>
          ) : ownerInfo.primary_owner ? (
            ownerInfo.primary_owner
          ) : (
            <Typography.Text type="secondary">未分配</Typography.Text>
          )}
        </Descriptions.Item>
        <Descriptions.Item label="AI 状态">
          {ownerState === 'loading' ? '…' : ownerInfo?.ok
            ? (ownerInfo.ai_state === 1 ? '已接入' : '已关闭')
            : '—'}
          {ownerInfo?.ok && ownerInfo.takeover ? (
            <Tag color="red" style={{ marginLeft: 8 }}>人工接管</Tag>
          ) : null}
        </Descriptions.Item>
        <Descriptions.Item label="全部负责人" span={2}>
          {ownerInfo?.ok && ownerInfo.owners.length > 0 ? (
            <Space size={4} wrap>
              {ownerInfo.owners.map((o) => (
                <Tag key={o} color={o === ownerInfo.primary_owner ? 'blue' : 'default'}>
                  {o}
                </Tag>
              ))}
            </Space>
          ) : (
            <Typography.Text type="secondary">—</Typography.Text>
          )}
        </Descriptions.Item>
      </Descriptions>

      <Divider style={{ margin: '16px 0' }} />

      {/* 可编辑字段区 */}
      <Form form={form} layout="vertical" className={styles.form}>
        <div className={styles.formGrid}>
          <Form.Item
            label="客户姓名"
            name="pushname"
            rules={[{ required: true, message: '请输入客户姓名' }]}
          >
            <Input disabled={!editing} maxLength={100} placeholder="请输入" />
          </Form.Item>

          <Form.Item
            label="负责人"
            name="recipient"
            rules={[{ required: true, message: '请输入负责人' }]}
          >
            <Input disabled={!editing || !isAdmin} maxLength={50} placeholder="请输入" />
          </Form.Item>

          <Form.Item label="国家" name="country">
            <Input disabled={!editing} maxLength={50} placeholder="客户所在国家" />
          </Form.Item>

          <Form.Item label="公司名称" name="company">
            <Input disabled={!editing} maxLength={100} placeholder="公司名称" />
          </Form.Item>

          <Form.Item label="客户邮箱" name="email">
            <Input disabled={!editing} maxLength={80} placeholder="客户邮箱" />
          </Form.Item>

          <Form.Item label="询盘来源" name="source">
            <Input disabled={!editing} maxLength={50} placeholder="询盘来源" />
          </Form.Item>

          <Form.Item label="产品类型" name="product">
            <Input disabled={!editing} maxLength={50} placeholder="产品类型" />
          </Form.Item>

          <Form.Item label="跟进状态" name="follow_lable">
            <Input disabled={!editing} maxLength={50} placeholder="跟进状态标签" />
          </Form.Item>

          <Form.Item label="客户星级" name="star_rating">
            <Input disabled={!editing} maxLength={10} placeholder="如 A / B / C / ⭐⭐⭐" />
          </Form.Item>
        </div>

        <Form.Item label="客户信息" name="user_info">
          <Input.TextArea disabled={!editing} rows={3} placeholder="客户详细信息" />
        </Form.Item>

        <Form.Item label="项目信息" name="project_info">
          <Input.TextArea disabled={!editing} rows={3} placeholder="项目相关信息" />
        </Form.Item>

        <Form.Item label="备注" name="remarks">
          <Input.TextArea disabled={!editing} rows={2} placeholder="备注" />
        </Form.Item>
      </Form>
    </Modal>
  );
};

export default CustomerDetailModal;
