import { useState, useEffect } from 'react';
import { Modal, Table, Input, message } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type { Customer } from '../../types';
import { fetchCustomerList } from '../../api';

export interface CustomerPickResult {
  pushname: string;
  company: string;
  recipient: string;
  phone_number: string;
  email: string;
}

interface CustomerPickerModalProps {
  open: boolean;
  onClose: () => void;
  onSelect: (result: CustomerPickResult) => void;
}

/** 去掉 WhatsApp 后缀 */
const stripSuffix = (phone: string) => phone.replace(/@c\.us$/, '');

/**
 * 客户选择弹窗
 * 显示 customers 表全部字段，搜索 + 点击行自动填入 pushname / company / recipient
 */
const CustomerPickerModal: React.FC<CustomerPickerModalProps> = ({
  open,
  onClose,
  onSelect,
}) => {
  const [data, setData] = useState<Customer[]>([]);
  const [loading, setLoading] = useState(false);
  const [search, setSearch] = useState('');

  const fetchData = async (searchVal?: string) => {
    setLoading(true);
    try {
      const res = await fetchCustomerList({
        page: 1,
        page_size: 100,
        search: searchVal || undefined,
      });
      setData(res.data ?? []);
    } catch {
      message.error('加载客户列表失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open) {
      setSearch('');
      fetchData();
    }
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  const columns: ColumnsType<Customer> = [
    { key: 'pushname', dataIndex: 'pushname', title: '客户姓名', width: 110, ellipsis: true },
    { key: 'phone_number', dataIndex: 'phone_number', title: 'WhatsApp', width: 140,
      render: (v: string) => stripSuffix(v), ellipsis: true },
    { key: 'country', dataIndex: 'country', title: '国家', width: 70, ellipsis: true },
    { key: 'company', dataIndex: 'company', title: '公司名称', width: 110, ellipsis: true },
    { key: 'recipient', dataIndex: 'recipient', title: '负责人', width: 80, ellipsis: true },
    { key: 'email', dataIndex: 'email', title: '邮箱', width: 160, ellipsis: true },
    { key: 'source', dataIndex: 'source', title: '询盘来源', width: 80, ellipsis: true },
    { key: 'product', dataIndex: 'product', title: '产品类型', width: 80, ellipsis: true },
    { key: 'star_rating', dataIndex: 'star_rating', title: '星级', width: 50 },
  ];

  return (
    <Modal
      title="选择客户"
      open={open}
      onCancel={onClose}
      width={1000}
      footer={null}
      destroyOnClose
    >
      <Input.Search
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        onSearch={(v) => fetchData(v)}
        placeholder="搜索客户姓名 / 手机号"
        style={{ marginBottom: 12, width: 300 }}
        allowClear
      />
      <Table<Customer>
        rowKey="id"
        columns={columns}
        dataSource={data}
        loading={loading}
        size="small"
        scroll={{ y: 400, x: 950 }}
        pagination={false}
        onRow={(record) => ({
          onClick: () => {
            onSelect({
              pushname: record.pushname ?? '',
              company: record.company ?? '',
              recipient: record.recipient ?? '',
              phone_number: stripSuffix(record.phone_number ?? ''),
              email: record.email ?? '',
            });
            onClose();
          },
          style: { cursor: 'pointer' },
        })}
        locale={{ emptyText: '暂无客户数据' }}
      />
      <div style={{ marginTop: 8, color: '#94a3b8', fontSize: 12 }}>
        点击任意行即可选择客户，自动填入客户姓名 / 公司名称 / 负责人，最多显示 100 条
      </div>
    </Modal>
  );
};

export default CustomerPickerModal;
