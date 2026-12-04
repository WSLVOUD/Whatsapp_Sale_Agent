import { useState, useEffect } from 'react';
import { Modal, Form, Input, Select, InputNumber, Button, Space, Typography, message, Popconfirm } from 'antd';
import { EditOutlined, CloseOutlined, SaveOutlined, DeleteOutlined, SearchOutlined } from '@ant-design/icons';
import type { Business, BusinessUpdateData } from '../../types';
import { TYPE_LABEL_OPTIONS, STATE_OPTIONS, STAGE_OPTIONS, STAGE_DERIVE_MAP } from '../../constants';
import { useAuthStore } from '../../stores';
import CustomerPickerModal, { type CustomerPickResult } from '../../components/CustomerPickerModal';

const { Text } = Typography;

interface BusinessDetailModalProps {
  business: Business | null;
  open: boolean;
  onClose: () => void;
  onUpdate: (id: number, data: BusinessUpdateData) => Promise<{ status: string; message: string; updated: boolean }>;
  onDelete: (id: number) => Promise<boolean>;
}

const sectionTitle: React.CSSProperties = {
  fontSize: 13,
  fontWeight: 600,
  marginBottom: 12,
  display: 'block',
};

const leftPanel: React.CSSProperties = {
  flex: 1,
  background: '#fafafa',
  borderRadius: 8,
  padding: '16px 20px',
  border: '1px solid #f0f0f0',
};

const rightPanel: React.CSSProperties = {
  flex: 1,
  background: '#f6f8ff',
  borderRadius: 8,
  padding: '16px 20px',
  border: '1px solid #e8ecf8',
};

/**
 * 商机详情 / 编辑模态框（查看 + 编辑 + 删除 三合一）
 * 左侧手动填写区 / 右侧自动填写区。
 * 非管理员账号：编辑时负责人字段锁定为自己的姓名。
 */
const BusinessDetailModal: React.FC<BusinessDetailModalProps> = ({
  business,
  open,
  onClose,
  onUpdate,
  onDelete,
}) => {
  const [editing, setEditing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [form] = Form.useForm<BusinessUpdateData>();
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === 'admin';

  useEffect(() => {
    if (business && open) {
      setEditing(false);
      form.setFieldsValue({
        order_name: business.order_name ?? '',
        company: business.company ?? '',
        pushname: business.pushname ?? '',
        type_label: business.type_label ?? '',
        recipient: business.recipient ?? '',
        state: business.state ?? '',
        stage: business.stage ?? '',
        win_rate: business.win_rate ?? undefined,
        expected_amount: business.expected_amount ?? undefined,
        deal_amount: business.deal_amount ?? undefined,
        remarks: business.remarks ?? '',
      });
    }
  }, [business, open, form]);

  const handleSelectCustomer = (result: CustomerPickResult) => {
    form.setFieldsValue({
      pushname: result.pushname,
      company: result.company || undefined,
      // 非管理员：负责人始终用自己的姓名，不从客户表覆盖
      recipient: isAdmin ? (result.recipient || undefined) : user?.name,
    });
  };

  const handleStageChange = (stage: string | undefined) => {
    if (stage && STAGE_DERIVE_MAP[stage]) {
      const derived = STAGE_DERIVE_MAP[stage];
      form.setFieldsValue({ state: derived.state, win_rate: derived.win_rate });
    }
  };

  const handleSave = async () => {
    if (!business) return;
    try {
      const values = await form.validateFields();
      setSaving(true);
      const result = await onUpdate(business.id, values);
      if (result.updated) {
        message.success('更新成功');
        setEditing(false);
      } else {
        message.info(result.message || '没有字段被更新');
      }
    } catch {
      // 校验失败
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    if (!business) return;
    setDeleting(true);
    const ok = await onDelete(business.id);
    setDeleting(false);
    if (ok) {
      message.success('删除成功');
      onClose();
    }
  };

  if (!business) return null;

  return (
    <>
      <Modal
        title={editing ? '编辑商机' : '商机详情'}
        open={open}
        onCancel={() => { setEditing(false); onClose(); }}
        width={780}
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
              <Popconfirm
                title="确定删除该商机记录？"
                onConfirm={handleDelete}
                okText="确定"
                cancelText="取消"
              >
                <Button danger loading={deleting} icon={<DeleteOutlined />}>删除</Button>
              </Popconfirm>
              <Button onClick={() => { setEditing(false); onClose(); }}>关闭</Button>
              <Button type="primary" onClick={() => setEditing(true)} icon={<EditOutlined />}>
                编辑
              </Button>
            </Space>
          )
        }
        destroyOnClose
      >
        <Form form={form} layout="vertical">
          <div style={{ display: 'flex', gap: 20 }}>
            {/* ======== 左侧：手动填写 ======== */}
            <div style={leftPanel}>
              <Text style={sectionTitle} type="secondary">✍️ 手动填写</Text>

              <Form.Item
                label="商机名称"
                name="order_name"
                rules={[{ required: true, message: '请输入商机名称' }]}
              >
                <Input disabled={!editing} maxLength={120} />
              </Form.Item>

              <Form.Item label="商机类型" name="type_label">
                <Select
                  disabled={!editing}
                  allowClear
                  options={TYPE_LABEL_OPTIONS.map((v) => ({ value: v, label: v }))}
                />
              </Form.Item>

              {/* 客户名称 */}
              <Form.Item label="客户名称" required style={{ marginBottom: 0 }}>
                {editing ? (
                  <div style={{ display: 'flex', gap: 8 }}>
                    <Form.Item
                      name="pushname"
                      rules={[{ required: true, message: '请选择客户名称' }]}
                      noStyle
                    >
                      <Input readOnly placeholder="点击右侧按钮选择" style={{ flex: 1 }} />
                    </Form.Item>
                    <Button size="small" icon={<SearchOutlined />} onClick={() => setPickerOpen(true)}>
                      选择
                    </Button>
                  </div>
                ) : (
                  <Form.Item name="pushname" noStyle>
                    <Input disabled />
                  </Form.Item>
                )}
              </Form.Item>
              {editing && (
                <Text type="secondary" style={{ fontSize: 11, display: 'block', marginTop: -2, marginBottom: 8 }}>
                  从客户表选取 → 右侧自动填入公司名称 / 负责人
                </Text>
              )}

              <Form.Item label="销售阶段" name="stage">
                <Select
                  disabled={!editing}
                  allowClear
                  onChange={handleStageChange}
                  options={STAGE_OPTIONS.map((v) => ({ value: v, label: v }))}
                />
              </Form.Item>
            </div>

            {/* ======== 右侧：自动填写 ======== */}
            <div style={rightPanel}>
              <Text style={sectionTitle} type="secondary">🤖 自动填写</Text>

              <Form.Item label="公司名称" name="company">
                <Input disabled={!editing} maxLength={100} />
              </Form.Item>

              <Form.Item
                label="负责人姓名"
                name="recipient"
                rules={[{ required: true, message: '请输入负责人姓名' }]}
              >
                <Input disabled={!editing || !isAdmin} maxLength={15} />
              </Form.Item>

              <Form.Item label="状态" name="state">
                <Select
                  disabled={!editing}
                  options={STATE_OPTIONS.map((v) => ({ value: v, label: v }))}
                />
              </Form.Item>

              <Form.Item label="赢率" name="win_rate">
                <InputNumber disabled={!editing} min={0} max={100} style={{ width: '100%' }} />
              </Form.Item>
            </div>
          </div>

          {/* ======== 第三区域：金额 ======== */}
          <div style={{
            display: 'flex', gap: 20, marginTop: 16,
            background: '#fefdf6', borderRadius: 8, padding: '12px 20px',
            border: '1px solid #f5f0e0',
          }}>
            <Text style={{ ...sectionTitle, marginBottom: 0, alignSelf: 'center', marginRight: 8 }} type="secondary">
              💰 金额信息
            </Text>
            <Form.Item label="预计销售金额 (USD)" name="expected_amount" style={{ flex: 1, marginBottom: 0 }}>
              <InputNumber disabled={!editing} min={0} step={0.01} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item label="成交金额 (USD)" name="deal_amount" style={{ flex: 1, marginBottom: 0 }}>
              <InputNumber disabled={!editing} min={0} step={0.01} style={{ width: '100%' }} />
            </Form.Item>
          </div>

          {/* 商机备注（全宽） */}
          <Form.Item label="商机备注" name="remarks" style={{ marginTop: 16, marginBottom: 0 }}>
            <Input.TextArea disabled={!editing} rows={2} />
          </Form.Item>
        </Form>
      </Modal>

      <CustomerPickerModal
        open={pickerOpen}
        onClose={() => setPickerOpen(false)}
        onSelect={handleSelectCustomer}
      />
    </>
  );
};

export default BusinessDetailModal;
