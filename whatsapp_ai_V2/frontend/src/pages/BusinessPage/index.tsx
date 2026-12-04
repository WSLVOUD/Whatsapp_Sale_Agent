import { useEffect, useState } from 'react';
import { Button, Input, Select, Space } from 'antd';
import { PlusOutlined, SearchOutlined, ReloadOutlined } from '@ant-design/icons';
import { useBusinessStore, useAuthStore } from '../../stores';
import { STATE_OPTIONS } from '../../constants';
import type { Business } from '../../types';
import BusinessTable from './BusinessTable';
import CreateBusinessModal from './CreateBusinessModal';
import BusinessDetailModal from './BusinessDetailModal';
import styles from './styles.module.css';


/**
 * 商机信息页面（容器组件）
 * 列表 + 新建 + 查看/编辑/删除。
 * 非管理员账号：隐藏负责人筛选，只能看到自己的记录。
 */
const BusinessPage: React.FC = () => {
  const {
    businesses,
    loading,
    submitting,
    currentPage,
    totalCount,
    filterState,
    fetchList,
    setRecipientFilter,
    setStateFilter,
    setSearchFilter,
    setPage,
    resetFilters,
    submitCreate,
    updateInfo,
    remove,
  } = useBusinessStore();
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === 'admin';

  const [createOpen, setCreateOpen] = useState(false);
  const [selected, setSelected] = useState<Business | null>(null);
  const [detailOpen, setDetailOpen] = useState(false);

  useEffect(() => { fetchList(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const [searchInput, setSearchInput] = useState('');
  const [recipientInput, setRecipientInput] = useState('');

  const handleSearch = () => setSearchFilter(searchInput.trim());
  const handleRecipientQuery = () => setRecipientFilter(recipientInput.trim());
  const handleReset = () => { setSearchInput(''); setRecipientInput(''); resetFilters(); };

  const handleRowClick = (biz: Business) => { setSelected(biz); setDetailOpen(true); };

  return (
    <div className={styles.page}>
      <div className={styles.topBar}>
        <span className={styles.title}>商机信息</span>
        <Space>
          <Input.Search
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            onSearch={handleSearch}
            placeholder="搜索商机名称或客户名"
            className={styles.searchInput}
            allowClear
          />
          {isAdmin && (
            <>
              <Input
                value={recipientInput}
                onChange={(e) => setRecipientInput(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleRecipientQuery()}
                placeholder="输入负责人"
                className={styles.recipientInput}
                allowClear
              />
              <Button size="small" icon={<SearchOutlined />} onClick={handleRecipientQuery}>查询</Button>
            </>
          )}
          <Select
            value={filterState || undefined}
            onChange={(v) => setStateFilter(v ?? '')}
            placeholder="状态"
            allowClear
            className={styles.stateSelect}
            options={STATE_OPTIONS.map((v) => ({ value: v, label: v }))}
          />
          <Button size="small" icon={<ReloadOutlined />} onClick={handleReset}>重置</Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
            新建商机
          </Button>
        </Space>
      </div>

      <div className={styles.tableWrapper}>
        <div className={styles.tableCard}>
          <BusinessTable
            dataSource={businesses}
            loading={loading}
            currentPage={currentPage}
            totalCount={totalCount}
            onPageChange={setPage}
            onRowClick={handleRowClick}
          />
        </div>
      </div>

      <CreateBusinessModal
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        onSubmit={submitCreate}
        submitting={submitting}
      />

      <BusinessDetailModal
        business={selected}
        open={detailOpen}
        onClose={() => { setDetailOpen(false); setSelected(null); }}
        onUpdate={updateInfo}
        onDelete={remove}
      />
    </div>
  );
};

export default BusinessPage;
