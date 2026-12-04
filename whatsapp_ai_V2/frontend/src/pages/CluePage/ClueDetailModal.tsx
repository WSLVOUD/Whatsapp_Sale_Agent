import { useState, useEffect } from 'react';
import { Modal, Form, Input, Select, Button, Space, Descriptions, message, Divider } from 'antd';
import { EditOutlined, CloseOutlined, SaveOutlined } from '@ant-design/icons';
import type { Clue, ClueUpdateData } from '../../types';
import { SOURCE_OPTIONS, FOLLOW_UP_STATUS_OPTIONS, LEAD_LEVEL_OPTIONS } from '../../constants';
import { useAuthStore } from '../../stores';
import styles from './styles.module.css';


interface ClueDetailModalProps {
  clue: Clue | null;
  open: boolean;
  onClose: () => void;
  onUpdate: (id: number, data: ClueUpdateData) => Promise<{ status: string; message: string; updated: boolean }>;
}

/**
 * 线索详情 / 编辑模态框
 * 默认只读，点击"编辑"切换为可编辑模式。
 * 非管理员账号：编辑时负责人字段锁定为自己的姓名。
 */
const ClueDetailModal: React.FC<ClueDetailModalProps> = ({
  clue,
  open,
  onClose,
  onUpdate,
}) => {
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm<ClueUpdateData>();
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === 'admin';

  useEffect(() => {
    if (clue) {
      setEditing(false);
      form.setFieldsValue({
        customer_name: clue.customer_name ?? '',
        owner: clue.owner ?? '',
        source: clue.source ?? '',
        follow_up_status: clue.follow_up_status ?? '',
        product_category: clue.product_category ?? '',
        lead_level: clue.lead_level ?? '',
        company_name: clue.company_name ?? '',
        country_region: clue.country_region ?? '',
        remark: clue.remark ?? '',
        email: clue.email ?? '',
        whatsapp: clue.whatsapp ?? '',
      });
    }
  }, [clue, form]);

  const handleSave = async () => {
    if (!clue) return;
    try {
      const values = await form.validateFields();
      setSaving(true);
      const result = await onUpdate(clue.id, values);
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

  if (!clue) return null;

  return (
    <Modal
      title={editing ? '编辑线索' : '线索详情'}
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
        <Descriptions.Item label="创建时间">{clue.create_time || '-'}</Descriptions.Item>
        <Descriptions.Item label="预计退公海日期">{clue.expected_return_public_date || '-'}</Descriptions.Item>
      </Descriptions>

      <Divider style={{ margin: '16px 0' }} />

      {/* 可编辑字段区 */}
      <Form form={form} layout="vertical" className={styles.form}>
        <div className={styles.formGrid}>
          <Form.Item
            label="客户姓名"
            name="customer_name"
            rules={[{ required: true, message: '请输入客户姓名' }]}
          >
            <Input disabled={!editing} maxLength={15} placeholder="请输入" />
          </Form.Item>

          <Form.Item
            label="负责人"
            name="owner"
            rules={[{ required: true, message: '请输入负责人' }]}
          >
            <Input disabled={!editing || !isAdmin} maxLength={10} placeholder="请输入" />
          </Form.Item>

          <Form.Item
            label="线索来源"
            name="source"
            rules={[{ required: true, message: '请选择线索来源' }]}
          >
            <Select
              disabled={!editing}
              placeholder="请选择"
              options={SOURCE_OPTIONS.map((v) => ({ value: v, label: v }))}
            />
          </Form.Item>

          <Form.Item
            label="跟进状态"
            name="follow_up_status"
            rules={[{ required: true, message: '请选择跟进状态' }]}
          >
            <Select
              disabled={!editing}
              placeholder="请选择"
              options={FOLLOW_UP_STATUS_OPTIONS.map((v) => ({ value: v, label: v }))}
            />
          </Form.Item>

          <Form.Item
            label="需求产品大类"
            name="product_category"
            rules={[{ required: true, message: '请输入产品大类' }]}
          >
            <Input disabled={!editing} maxLength={10} placeholder="请输入" />
          </Form.Item>

          <Form.Item
            label="线索等级"
            name="lead_level"
            rules={[{ required: true, message: '请选择线索等级' }]}
          >
            <Select
              disabled={!editing}
              placeholder="请选择"
              options={LEAD_LEVEL_OPTIONS.map((v) => ({
                value: v,
                label: v === 'A' ? 'A - 高意向' : v === 'B' ? 'B - 中等' : v === 'C' ? 'C - 低意向' : 'D - 无意向',
              }))}
            />
          </Form.Item>

          <Form.Item
            label="公司名称"
            name="company_name"
            rules={[{ required: true, message: '请输入公司名称' }]}
          >
            <Input disabled={!editing} maxLength={30} placeholder="请输入" />
          </Form.Item>

          <Form.Item
            label="国家地区"
            name="country_region"
            rules={[{ required: true, message: '请输入国家地区' }]}
          >
            <Input disabled={!editing} maxLength={20} placeholder="请输入" />
          </Form.Item>

          <Form.Item
            label="邮箱"
            name="email"
            rules={[
              { required: true, message: '请输入邮箱' },
              { type: 'email', message: '请输入有效的邮箱地址' },
            ]}
          >
            <Input disabled={!editing} maxLength={20} placeholder="请输入" />
          </Form.Item>

          <Form.Item
            label="Whatsapp"
            name="whatsapp"
            rules={[{ required: true, message: '请输入 Whatsapp' }]}
          >
            <Input disabled={!editing} maxLength={25} placeholder="请输入" />
          </Form.Item>
        </div>

        <Form.Item
          label="需求备注"
          name="remark"
          rules={[{ required: true, message: '请输入需求备注' }]}
          className={styles.remarkField}
        >
          <Input.TextArea disabled={!editing} rows={3} placeholder="请输入需求备注" />
        </Form.Item>
      </Form>
    </Modal>
  );
};

export default ClueDetailModal;
