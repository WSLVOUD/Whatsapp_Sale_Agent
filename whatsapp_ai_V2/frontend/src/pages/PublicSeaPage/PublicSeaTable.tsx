import { Table } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type { PublicCustomer } from '../../types';
import { PUBLIC_CUSTOMER_COLUMNS } from '../../constants';
import ResizableTable from '../../components/ResizableTable';

interface PublicSeaTableProps {
  dataSource: PublicCustomer[];
  loading: boolean;
  currentPage: number;
  totalCount: number;
  onPageChange: (page: number) => void;
  onRowClick: (customer: PublicCustomer) => void;
}

/** 去掉 WhatsApp 号码的 @c.us 后缀 */
const stripWhatsAppSuffix = (phone: string): string => {
  return phone.replace(/@c\.us$/, '');
};

/**
 * 公海客户数据表格（展示组件）
 * 10 列：客户名称 / 公司名称 / 客户邮箱 / WhatsApp / 备注 / 商机数量 / 前负责人 / 退回原因 / 退回时间 / 退回次数
 */
const PublicSeaTable: React.FC<PublicSeaTableProps> = ({
  dataSource,
  loading,
  currentPage,
  totalCount,
  onPageChange,
  onRowClick,
}) => {
  const columns: ColumnsType<PublicCustomer> = PUBLIC_CUSTOMER_COLUMNS.map((col) => {
    const base = {
      key: col.key,
      dataIndex: col.key as string,
      title: col.title,
      ellipsis: { showTitle: false } as { showTitle: boolean },
    };

    switch (col.key) {
      // WhatsApp: 去掉 @c.us 后缀
      case 'whatsapp_display':
        return {
          ...base,
          dataIndex: 'phone_number' as keyof PublicCustomer,
          render: (_: unknown, record: PublicCustomer) => (
            <span>{stripWhatsAppSuffix(record.phone_number)}</span>
          ),
        };

      default:
        return {
          ...base,
          render: (value: unknown) => {
            const text = value != null ? String(value) : '-';
            return (
              <span title={text}>
                {text.slice(0, 50)}
                {text.length > 50 ? '...' : ''}
              </span>
            );
          },
        };
    }
  }) as ColumnsType<PublicCustomer>;

  return (
    <ResizableTable storageKey="resizable:public-sea-table">
      <Table<PublicCustomer>
        rowKey="id"
        columns={columns}
        dataSource={dataSource}
        loading={loading}
        scroll={{ x: 1300 }}
        size="middle"
        onRow={(record) => ({
          onClick: () => onRowClick(record),
        })}
        pagination={{
          current: currentPage,
          total: totalCount,
          pageSize: 100,
          showSizeChanger: false,
          showQuickJumper: true,
          showTotal: (total, range) => `共 ${total} 条，第 ${range[0]}-${range[1]} 条`,
          onChange: onPageChange,
        }}
        locale={{
          emptyText: '暂无数据',
        }}
      />
    </ResizableTable>
  );
};

export default PublicSeaTable;
