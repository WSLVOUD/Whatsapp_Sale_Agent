import { Table } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type { Clue } from '../../types';
import { CLUE_COLUMNS } from '../../constants';
import ResizableTable from '../../components/ResizableTable';

interface ClueTableProps {
  dataSource: Clue[];
  loading: boolean;
  currentPage: number;
  totalCount: number;
  onPageChange: (page: number) => void;
  onRowClick: (clue: Clue) => void;
}

/**
 * 线索数据表格（展示组件）
 * 使用 Ant Design Table，列配置由 CLUE_COLUMNS 常量驱动
 */
const ClueTable: React.FC<ClueTableProps> = ({
  dataSource,
  loading,
  currentPage,
  totalCount,
  onPageChange,
  onRowClick,
}) => {
  const columns: ColumnsType<Clue> = CLUE_COLUMNS.map((col) => ({
    key: col.key,
    dataIndex: col.key,
    title: col.title,
    ellipsis: { showTitle: false },
    render: (value: unknown) => {
      const text = value != null ? String(value) : '-';
      return (
        <span title={text}>
          {text || '-'}
        </span>
      );
    },
  }));

  return (
    <ResizableTable storageKey="resizable:clue-table">
      <Table<Clue>
        rowKey="id"
        columns={columns}
        dataSource={dataSource}
        loading={loading}
        scroll={{ x: 1200 }}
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

export default ClueTable;
