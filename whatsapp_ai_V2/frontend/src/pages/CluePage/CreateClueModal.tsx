import { useEffect } from 'react';
import { Modal, Form, Input, Select, message } from 'antd';
import type { ClueFormData } from '../../types';
import {
  SOURCE_OPTIONS,
  FOLLOW_UP_STATUS_OPTIONS,
  LEAD_LEVEL_OPTIONS,
} from '../../constants';
import { useAuthStore } from '../../stores';
import styles from './styles.module.css';


interface CreateClueModalProps {
  open: boolean;
  onCancel: () => void;
  onSubmit: (data: ClueFormData) => Promise<boolean>;
  submitting: boolean;
}

/**
 * 新建线索模态框
 * 非管理员账号：负责人字段预填并锁定为当前用户姓名
 */
const CreateClueModal: React.FC<CreateClueModalProps> = ({
  open,
  onCancel,
  onSubmit,
  submitting,
}) => {
  const [form] = Form.useForm<ClueFormData>();
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === 'admin';

  // 打开时预填负责人（非管理员锁定为自己的姓名）
  useEffect(() => {
    if (open && !isAdmin && user) {
      form.setFieldsValue({ owner: user.name });
    }
  }, [open, isAdmin, user, form]);

  const requiredRule = (field: string) => [
    { required: true, message: `${field}为必填` },
  ];

  const handleOk = async () => {
    try {
      const values = await form.validateFields();
      const ok = await onSubmit(values);
      if (ok) {
        message.success('线索创建成功！');
        form.resetFields();
      }
    } catch {
      // 表单校验失败，antd 会自动展示错误
    }
  };

  const handleCancel = () => {
    form.resetFields();
    onCancel();
  };

  return (
    <Modal
      title="新建线索"
      open={open}
      onOk={handleOk}
      onCancel={handleCancel}
      confirmLoading={submitting}
      okText="确认创建"
      cancelText="取消"
      width={640}
      destroyOnClose
      className={styles.modal}
    >
      <Form
        form={form}
        layout="vertical"
        requiredMark="optional"
        className={styles.form}
      >
        <div className={styles.formGrid}>
          {/* 客户姓名 */}
          <Form.Item
            label="客户姓名"
            name="customer_name"
            rules={requiredRule('客户姓名')}
          >
            <Input maxLength={15} placeholder="请输入" />
          </Form.Item>

          {/* 负责人 */}
          <Form.Item
            label="负责人"
            name="owner"
            rules={requiredRule('负责人')}
          >
            <Input maxLength={10} placeholder="请输入" disabled={!isAdmin} />
          </Form.Item>

          {/* 线索来源 */}
          <Form.Item
            label="线索来源"
            name="source"
            rules={requiredRule('线索来源')}
          >
            <Select placeholder="请选择" options={SOURCE_OPTIONS.map((v) => ({ value: v, label: v }))} />
          </Form.Item>

          {/* 跟进状态 */}
          <Form.Item
            label="跟进状态"
            name="follow_up_status"
            rules={requiredRule('跟进状态')}
          >
            <Select
              placeholder="请选择"
              options={FOLLOW_UP_STATUS_OPTIONS.map((v) => ({ value: v, label: v }))}
            />
          </Form.Item>

          {/* 需求产品大类 */}
          <Form.Item
            label="需求产品大类"
            name="product_category"
            rules={requiredRule('需求产品大类')}
          >
            <Input maxLength={10} placeholder="请输入" />
          </Form.Item>

          {/* 线索等级 */}
          <Form.Item
            label="线索等级"
            name="lead_level"
            rules={requiredRule('线索等级')}
          >
            <Select
              placeholder="请选择"
              options={LEAD_LEVEL_OPTIONS.map((v) => ({
                value: v,
                label: v === 'A' ? 'A - 高意向' : v === 'B' ? 'B - 中等' : v === 'C' ? 'C - 低意向' : 'D - 无意向',
              }))}
            />
          </Form.Item>

          {/* 公司名称 */}
          <Form.Item
            label="公司名称"
            name="company_name"
            rules={requiredRule('公司名称')}
          >
            <Input maxLength={30} placeholder="请输入" />
          </Form.Item>

          {/* 国家地区 */}
          <Form.Item
            label="国家地区"
            name="country_region"
            rules={requiredRule('国家地区')}
          >
            <Input maxLength={20} placeholder="请输入" />
          </Form.Item>

          {/* 邮箱 */}
          <Form.Item
            label="邮箱"
            name="email"
            rules={[
              { required: true, message: '邮箱为必填' },
              { type: 'email', message: '请输入有效的邮箱地址' },
            ]}
          >
            <Input maxLength={20} placeholder="请输入" />
          </Form.Item>

          {/* Whatsapp */}
          <Form.Item
            label="Whatsapp"
            name="whatsapp"
            rules={requiredRule('Whatsapp')}
          >
            <Input maxLength={25} placeholder="请输入" />
          </Form.Item>
        </div>

        {/* 需求备注 —— 占整行 */}
        <Form.Item
          label="需求备注"
          name="remark"
          rules={requiredRule('需求备注')}
          className={styles.remarkField}
        >
          <Input.TextArea rows={3} placeholder="请输入需求备注" />
        </Form.Item>
      </Form>
    </Modal>
  );
};

export default CreateClueModal;
