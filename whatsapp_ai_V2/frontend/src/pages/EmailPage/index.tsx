import { useEffect, useState, useCallback } from 'react';
import { Tabs, Table, Input, Button, Select } from 'antd';
import { ReloadOutlined, MailOutlined } from '@ant-design/icons';
import type { ColumnsType } from 'antd/es/table';
import type { EmailMeta } from '../../types';
import { useAuthStore } from '../../stores';
import { fetchSentEmails, fetchReceivedEmails, fetchEmailAccounts } from '../../api/email';
import EmailContentModal from './EmailContentModal';
import ResizableTable from '../../components/ResizableTable';
import styles from './styles.module.css';


const EmailPage: React.FC = () => {
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === 'admin';

  const [tab, setTab] = useState<'sent' | 'received'>('sent');
  const [data, setData] = useState<EmailMeta[]>([]);
  const [loading, setLoading] = useState(false);
  const [pagination, setPagination] = useState({ page: 1, total: 0, pageSize: 20 });
  const [sentTotal, setSentTotal] = useState<number | null>(null);
  const [receivedTotal, setReceivedTotal] = useState<number | null>(null);
  const [search, setSearch] = useState('');
  const [searchVal, setSearchVal] = useState('');
  const [accountFilter, setAccountFilter] = useState<string | undefined>(undefined);
  const [accounts, setAccounts] = useState<string[]>([]);

  // 邮件内容
  const [contentOpen, setContentOpen] = useState(false);
  const [selectedFile, setSelectedFile] = useState('');

  // 加载可选账号列表（仅管理员）
  useEffect(() => {
    if (isAdmin) fetchEmailAccounts().then((r) => { if (r.code === 200) setAccounts(r.data.accounts); }).catch(() => {});
  }, [isAdmin]);

  const fetch = useCallback(async (page = 1) => {
    setLoading(true);
    try {
      const fetcher = tab === 'sent' ? fetchSentEmails : fetchReceivedEmails;
      const res = await fetcher(page, 20, searchVal || undefined, accountFilter);
      if (res.code === 200) {
        setData(res.data.list);
        setPagination({
          page: res.data.pagination.page,
          total: res.data.pagination.total,
          pageSize: res.data.pagination.page_size,
        });
        if (tab === 'sent') setSentTotal(res.data.pagination.total);
        else setReceivedTotal(res.data.pagination.total);
      }
    } catch { setData([]); }
    finally { setLoading(false); }
  }, [tab, searchVal, accountFilter]);

  useEffect(() => { fetch(); }, [fetch]);

  // 初始化时同时获取两个 tab 的数量
  useEffect(() => {
    fetchSentEmails(1, 1).then((r) => { if (r.code === 200) setSentTotal(r.data.pagination.total); }).catch(() => {});
    fetchReceivedEmails(1, 1).then((r) => { if (r.code === 200) setReceivedTotal(r.data.pagination.total); }).catch(() => {});
  }, []);

  const handleSearch = () => setSearchVal(search.trim());
  const handleReset = () => { setSearch(''); setSearchVal(''); setAccountFilter(undefined); };

  const columns: ColumnsType<EmailMeta> = [
    {
      key: 'subject', title: '主题', dataIndex: 'subject', width: 300, ellipsis: true,
      render: (v: string | null) => v || '(无主题)',
    },
    {
      key: 'from', title: tab === 'sent' ? '发件人' : '收件人/发件人',
      width: 200, ellipsis: true,
      render: (_, r) => tab === 'sent' ? r.sender : `${r.sender} → ${r.account_email || r.recipient_list || ''}`,
    },
    {
      key: 'date', title: '日期', dataIndex: 'send_date', width: 170, ellipsis: true,
      render: (v: string) => v ? new Date(v).toLocaleString('zh-CN') : '-',
    },
  ];

  return (
    <div className={styles.page}>
      <div className={styles.topBar}>
        <span className={styles.title}><MailOutlined style={{ marginRight: 8 }} />邮箱</span>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <Input.Search
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            onSearch={handleSearch}
            placeholder="搜索邮件主题"
            style={{ width: 260 }}
            allowClear
          />
          {isAdmin && (
            <Select
              allowClear
              placeholder="全部账号"
              style={{ minWidth: 180 }}
              value={accountFilter}
              onChange={(v) => setAccountFilter(v)}
              options={accounts.map((a) => ({ value: a, label: a }))}
              getPopupContainer={(t) => t.parentElement!}
            />
          )}
          <Button icon={<ReloadOutlined />} onClick={handleReset}>重置</Button>
        </div>
      </div>

      <div className={styles.content}>
        <Tabs activeKey={tab} onChange={(k) => { setTab(k as 'sent' | 'received'); setSearch(''); setSearchVal(''); }}
          items={[
            { key: 'sent', label: `发送箱${sentTotal != null ? ` (${sentTotal})` : ''}` },
            { key: 'received', label: `收件箱${receivedTotal != null ? ` (${receivedTotal})` : ''}` },
          ]}
        />
        <div className={styles.tableCard}>
          <ResizableTable storageKey="resizable:email-table">
            <Table<EmailMeta>
              rowKey="id"
              columns={columns}
              dataSource={data}
              loading={loading}
              size="middle"
              scroll={{ x: 700 }}
              pagination={{
                current: pagination.page,
                total: pagination.total,
                pageSize: pagination.pageSize,
                showSizeChanger: false,
                showQuickJumper: true,
                showTotal: (t, r) => `共 ${t} 条，第 ${r[0]}-${r[1]} 条`,
                onChange: (p) => fetch(p),
              }}
              onRow={(r) => ({
                onClick: () => { setSelectedFile(r.file_path); setContentOpen(true); },
                style: { cursor: 'pointer' },
              })}
              locale={{ emptyText: '暂无邮件' }}
            />
          </ResizableTable>
        </div>
      </div>

      <EmailContentModal
        open={contentOpen}
        filePath={selectedFile}
        onClose={() => { setContentOpen(false); setSelectedFile(''); }}
      />
    </div>
  );
};

export default EmailPage;
