import { useState } from 'react';
import { Table, Badge, Tooltip } from 'antd';
import { useAlertCountByPhone, AiAlertPanel } from '../../components/AiAlertBadge/useAiAlerts';
import { useResizableTable } from '../../components/ResizableTable/useResizableTable';
import type { ColumnsType } from 'antd/es/table';
import type { Customer } from '../../types';
import { CUSTOMER_COLUMNS } from '../../constants';

interface CustomerTableProps {
  dataSource: Customer[];
  loading: boolean;
  currentPage: number;
  totalCount: number;
  onPageChange: (page: number) => void;
  onRowClick: (customer: Customer) => void;
}

/** 去掉 WhatsApp 号码的 @c.us 后缀 */
const stripWhatsAppSuffix = (phone: string): string => {
  return phone.replace(/@c\.us$/, '');
};

/**
 * 客户数据表格（展示组件）
 * 9 列：客户姓名 / WhatsApp / 最近跟进时间 / 负责人 / 项目信息 / 客户信息 / 跟进状态 / 客户星级 / 备注
 */
const CustomerTable: React.FC<CustomerTableProps> = ({
  dataSource,
  loading,
  currentPage,
  totalCount,
  onPageChange,
  onRowClick,
}) => {
  const countByPhone = useAlertCountByPhone();
  const [panelPhone, setPanelPhone] = useState<string>('');
  const [panelName, setPanelName] = useState<string>('');
  // 列宽 / 表格高度 可拖拽（存在 localStorage，刷新后保持）
  const resizer = useResizableTable('resizable:customer-table');

  const columns: ColumnsType<Customer> = CUSTOMER_COLUMNS.map((col) => {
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
          dataIndex: 'phone_number' as keyof Customer,
          render: (_: unknown, record: Customer) => {
            const n = countByPhone[record.phone_number] || 0;
            return (
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <span>{stripWhatsAppSuffix(record.phone_number)}</span>
                {n > 0 && (
                  <Tooltip title={`${n} 条 AI 提醒需要你回答`}>
                    <Badge
                      count={n}
                      size="small"
                      style={{ cursor: 'pointer', boxShadow: '0 0 0 2px #fff' }}
                      onClick={(e) => {
                        e.stopPropagation();
                        setPanelPhone(record.phone_number);
                        setPanelName(record.pushname || '');
                      }}
                    />
                  </Tooltip>
                )}
              </span>
            );
          },
        };

      // 最近跟进时间: 优先取 sales.time，Fallback 取 customers.time
      case 'latest_time':
        return {
          ...base,
          render: (_: unknown, record: Customer) => {
            const t = record.sales_time || record.customer_time;
            return <span>{t || '-'}</span>;
          },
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
  }) as ColumnsType<Customer>;

  return (
    <>
      <div ref={resizer.ref}>
        <Table<Customer>
          rowKey="id"
          columns={columns}
          dataSource={dataSource}
          loading={loading}
          scroll={{ x: 1100 }}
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
      </div>

      {/* 点红点弹出的 AI 提醒悬浮框（约 1/4 屏幕） */}
      <AiAlertPanel
        phone={panelPhone}
        pushname={panelName}
        open={!!panelPhone}
        onClose={() => {
          setPanelPhone('');
          setPanelName('');
        }}
      />
    </>
  );
};

export default CustomerTable;
