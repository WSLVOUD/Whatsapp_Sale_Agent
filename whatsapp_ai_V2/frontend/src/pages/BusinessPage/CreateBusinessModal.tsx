import { useState, useEffect } from 'react';
import { Modal, Form, Input, Select, InputNumber, Button, message, Typography } from 'antd';
import { SearchOutlined } from '@ant-design/icons';
import type { BusinessFormData } from '../../types';
import { TYPE_LABEL_OPTIONS, STATE_OPTIONS, STAGE_OPTIONS, STAGE_DERIVE_MAP } from '../../constants';
import { useAuthStore } from '../../stores';
import CustomerPickerModal, { type CustomerPickResult } from '../../components/CustomerPickerModal';

const { Text } = Typography;

interface CreateBusinessModalProps {
  open: boolean;
  onCancel: () => void;
  onSubmit: (data: BusinessFormData) => Promise<boolean>;
  submitting: boolean;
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
 * 新建商机模态框
 * 左侧 = 手动填写区，右侧 = 自动填写区（颜色区分）
 * 非管理员账号：负责人字段预填并锁定为当前用户姓名
 */
const CreateBusinessModal: React.FC<CreateBusinessModalProps> = ({
  open,
  onCancel,
  onSubmit,
  submitting,
}) => {
  const [form] = Form.useForm<BusinessFormData>();
  const [pickerOpen, setPickerOpen] = useState(false);
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === 'admin';

  useEffect(() => {
    if (open) {
      form.resetFields();
      const defaults: Partial<BusinessFormData> = { state: '进行中', win_rate: 0 };
      if (!isAdmin && user) {
        defaults.recipient = user.name;   // 非管理员预填自己的姓名
      }
      form.setFieldsValue(defaults);
    }
  }, [open, isAdmin, user, form]);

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

  const handleOk = async () => {
    try {
      const values = await form.validateFields();
      const ok = await onSubmit(values);
      if (ok) {
        message.success('商机创建成功！');
        form.resetFields();
      }
    } catch {
      // 校验失败
    }
  };

  return (
    <>
      <Modal
        title="新建商机"
        open={open}
        onOk={handleOk}
        onCancel={() => { form.resetFields(); onCancel(); }}
        confirmLoading={submitting}
        okText="确认创建"
        cancelText="取消"
        width={780}
        destroyOnClose
      >
        <Form form={form} layout="vertical">
          {/* 左右分区 */}
          <div style={{ display: 'flex', gap: 20 }}>
            {/* ======== 左侧：手动填写 ======== */}
            <div style={leftPanel}>
              <Text style={sectionTitle} type="secondary">✍️ 手动填写</Text>

              <Form.Item
                label="商机名称"
                name="order_name"
                rules={[{ required: true, message: '请输入商机名称' }]}
              >
                <Input maxLength={120} placeholder="请输入" />
              </Form.Item>

              <Form.Item label="商机类型" name="type_label">
                <Select
                  placeholder="请选择"
                  allowClear
                  options={TYPE_LABEL_OPTIONS.map((v) => ({ value: v, label: v }))}
                />
              </Form.Item>

              {/* 客户名称 + 选择按钮 */}
              <Form.Item label="客户名称" required style={{ marginBottom: 0 }}>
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
              </Form.Item>
              <Text type="secondary" style={{ fontSize: 11, display: 'block', marginTop: -2, marginBottom: 8 }}>
                从客户表选取 → 右侧自动填入公司名称 / 负责人
              </Text>

              <Form.Item label="销售阶段" name="stage">
                <Select
                  placeholder="请选择 → 自动推导状态/赢率"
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
                <Input maxLength={100} placeholder="由客户名称自动填入" />
              </Form.Item>

              <Form.Item
                label="负责人姓名"
                name="recipient"
                rules={[{ required: true, message: '请输入负责人姓名' }]}
              >
                <Input maxLength={15} placeholder="由客户名称自动填入" disabled={!isAdmin} />
              </Form.Item>

              <Form.Item label="状态" name="state">
                <Select
                  placeholder="由销售阶段自动推导"
                  options={STATE_OPTIONS.map((v) => ({ value: v, label: v }))}
                />
              </Form.Item>

              <Form.Item label="赢率" name="win_rate">
                <InputNumber min={0} max={100} style={{ width: '100%' }} placeholder="由销售阶段自动推导" />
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
            <Form.Item label="预计销售金额" name="expected_amount" style={{ flex: 1, marginBottom: 0 }}>
              <InputNumber min={0} step={0.01} placeholder="USD" style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item label="成交金额" name="deal_amount" style={{ flex: 1, marginBottom: 0 }}>
              <InputNumber min={0} step={0.01} placeholder="USD" style={{ width: '100%' }} />
            </Form.Item>
          </div>

          {/* 商机备注（全宽） */}
          <Form.Item label="商机备注" name="remarks" style={{ marginTop: 16, marginBottom: 0 }}>
            <Input.TextArea rows={2} placeholder="请输入" />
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

export default CreateBusinessModal;
