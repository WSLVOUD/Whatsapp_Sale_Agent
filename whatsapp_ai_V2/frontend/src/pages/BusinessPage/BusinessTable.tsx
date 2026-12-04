import { Table } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type { Business } from '../../types';
import { BUSINESS_COLUMNS } from '../../constants';
import ResizableTable from '../../components/ResizableTable';

interface BusinessTableProps {
  dataSource: Business[];
  loading: boolean;
  currentPage: number;
  totalCount: number;
  onPageChange: (page: number) => void;
  onRowClick: (business: Business) => void;
}

/**
 * 商机数据表格（展示组件），12 列
 */
const BusinessTable: React.FC<BusinessTableProps> = ({
  dataSource,
  loading,
  currentPage,
  totalCount,
  onPageChange,
  onRowClick,
}) => {
  const columns: ColumnsType<Business> = BUSINESS_COLUMNS.map((col) => {
    const base = {
      key: col.key,
      dataIndex: col.key as string,
      title: col.title,
      ellipsis: { showTitle: false } as { showTitle: boolean },
    };

    switch (col.key) {
      case 'expected_amount_display':
        return {
          ...base,
          dataIndex: 'expected_amount' as keyof Business,
          render: (value: number | null) =>
            value != null ? <span>{value.toLocaleString()} USD</span> : <span>-</span>,
        };
      case 'deal_amount_display':
        return {
          ...base,
          dataIndex: 'deal_amount' as keyof Business,
          render: (value: number | null) =>
            value != null ? <span>{value.toLocaleString()} USD</span> : <span>-</span>,
        };
      default:
        return {
          ...base,
          render: (value: unknown) => {
            const text = value != null ? String(value) : '-';
            return <span title={text}>{text || '-'}</span>;
          },
        };
    }
  }) as ColumnsType<Business>;

  return (
    <ResizableTable storageKey="resizable:business-table">
      <Table<Business>
        rowKey="id"
        columns={columns}
        dataSource={dataSource}
        loading={loading}
        scroll={{ x: 1400 }}
        size="middle"
        onRow={(record) => ({ onClick: () => onRowClick(record) })}
        pagination={{
          current: currentPage,
          total: totalCount,
          pageSize: 100,
          showSizeChanger: false,
          showQuickJumper: true,
          showTotal: (total, range) => `共 ${total} 条，第 ${range[0]}-${range[1]} 条`,
          onChange: onPageChange,
        }}
        locale={{ emptyText: '暂无数据' }}
      />
    </ResizableTable>
  );
};

export default BusinessTable;
