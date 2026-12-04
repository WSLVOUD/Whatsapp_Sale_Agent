import { useState, useEffect } from 'react';
import { Modal, Form, Input, Button, Space, Descriptions, message, Divider, Popconfirm } from 'antd';
import { EditOutlined, CloseOutlined, SaveOutlined, UserSwitchOutlined, HistoryOutlined } from '@ant-design/icons';
import type { PublicCustomer, PublicCustomerUpdateData } from '../../types';
import { useAuthStore } from '../../stores';
import styles from './styles.module.css';


interface PublicSeaDetailModalProps {
  customer: PublicCustomer | null;
  open: boolean;
  onClose: () => void;
  onUpdate: (id: number, data: PublicCustomerUpdateData) => Promise<{ status: string; message: string; updated: boolean }>;
  onClaim: (customer: PublicCustomer) => void;                         // 捞起客户回调
  onViewHistory: (phone: string, email: string | null) => void;       // 查看对接历史回调
}

/** 去掉 WhatsApp 后缀 */
const stripSuffix = (phone: string) => phone.replace(/@c\.us$/, '');

/**
 * 公海客户详情 / 编辑模态框
 * 默认只读模式，点击"编辑"切换为可编辑模式
 */
const PublicSeaDetailModal: React.FC<PublicSeaDetailModalProps> = ({
  customer,
  open,
  onClose,
  onUpdate,
  onClaim,
  onViewHistory,
}) => {
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm<PublicCustomerUpdateData>();
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === 'admin';

  // 打开/切换客户时重置编辑状态并回填数据
  useEffect(() => {
    if (customer) {
      setEditing(false);
      form.setFieldsValue({
        pushname: customer.pushname ?? '',
        company: customer.company ?? '',
        email: customer.email ?? '',
        remarks: customer.remarks ?? '',
        return_reason: customer.return_reason ?? '',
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
      title={editing ? '编辑公海客户信息' : '公海客户详情'}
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
            {/* 捞起客户（管理员不显示，因为管理员不负责具体客户） */}
            {!isAdmin && (
              <Popconfirm
                title={`确定将客户 "${customer.pushname || stripSuffix(customer.phone_number)}" 捞起为自己的客户？`}
                onConfirm={() => onClaim(customer)}
                okText="确定"
                cancelText="取消"
              >
                <Button icon={<UserSwitchOutlined />} style={{ borderColor: '#10b981', color: '#10b981' }}>
                  捞起客户
                </Button>
              </Popconfirm>
            )}

            {/* 对接历史 */}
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
        <Descriptions.Item label="商机数量">
          {customer.business_count}
        </Descriptions.Item>
        <Descriptions.Item label="前负责人">
          {customer.recipient || '-'}
        </Descriptions.Item>
        <Descriptions.Item label="退回次数">
          {customer.return_counts ?? '-'}
        </Descriptions.Item>
        <Descriptions.Item label="退回时间" span={2}>
          {customer.return_time || '-'}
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
            label="公司名称"
            name="company"
          >
            <Input disabled={!editing} maxLength={100} placeholder="公司名称" />
          </Form.Item>

          <Form.Item
            label="客户邮箱"
            name="email"
          >
            <Input disabled={!editing} maxLength={80} placeholder="客户邮箱" />
          </Form.Item>

          <Form.Item label="退回原因" name="return_reason">
            <Input disabled={!editing} maxLength={500} placeholder="退回原因" />
          </Form.Item>
        </div>

        <Form.Item label="备注" name="remarks">
          <Input.TextArea disabled={!editing} rows={3} placeholder="备注" />
        </Form.Item>
      </Form>
    </Modal>
  );
};

export default PublicSeaDetailModal;
