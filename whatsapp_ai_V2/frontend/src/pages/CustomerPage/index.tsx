import { useEffect, useState } from 'react';
import { Select, Input, Button } from 'antd';
import { SearchOutlined, ReloadOutlined } from '@ant-design/icons';
import { useCustomerStore, useAuthStore } from '../../stores';
import { STATE_FOLLOW_MAP } from '../../constants';
import type { Customer } from '../../types';
import CustomerTable from './CustomerTable';
import CustomerDetailModal from './CustomerDetailModal';
import HistoryChatModal from '../PublicSeaPage/HistoryChatModal';
import styles from './styles.module.css';


/**
 * 客户管理页面（容器组件）
 * 支持按负责人、跟进状态、手机号/姓名筛选 + 点击行查看/编辑详情。
 * 非管理员账号：隐藏负责人筛选，只能看到自己的记录。
 */
const CustomerPage: React.FC = () => {
  const {
    customers,
    loading,
    currentPage,
    totalCount,
    filterRecipient,
    filterStateFollow,
    filterSearch,
    fetchCustomers,
    setRecipientFilter,
    setStateFollowFilter,
    setSearchFilter,
    setPage,
    resetFilters,
    updateCustomerInfo,
  } = useCustomerStore();
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === 'admin';

  // 首次加载
  useEffect(() => {
    fetchCustomers();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // 本地筛选输入
  const [searchInput, setSearchInput] = useState(filterSearch);
  const [recipientInput, setRecipientInput] = useState(filterRecipient);

  // 详情/编辑模态框状态
  const [selectedCustomer, setSelectedCustomer] = useState<Customer | null>(null);
  const [modalOpen, setModalOpen] = useState(false);

  // 对接历史模态框状态
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyPhone, setHistoryPhone] = useState('');
  const [historyEmail, setHistoryEmail] = useState<string | null>(null);

  const handleSearch = () => {
    setSearchFilter(searchInput.trim());
  };

  const handleRecipientQuery = () => {
    setRecipientFilter(recipientInput.trim());
  };

  const handleReset = () => {
    setSearchInput('');
    setRecipientInput('');
    resetFilters();
  };

  const handleRowClick = (customer: Customer) => {
    setSelectedCustomer(customer);
    setModalOpen(true);
  };

  const handleModalClose = () => {
    setModalOpen(false);
    setSelectedCustomer(null);
  };

  const handleViewHistory = (phone: string, email: string | null) => {
    setHistoryPhone(phone);
    setHistoryEmail(email);
    setHistoryOpen(true);
  };

  return (
    <div className={styles.page}>
      {/* 顶部栏 */}
      <div className={styles.topBar}>
        <span className={styles.title}>客户管理</span>
        <div className={styles.topActions}>
          <Input.Search
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            onSearch={handleSearch}
            placeholder="搜索手机号或客户名"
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
              <Button type="default" size="small" icon={<SearchOutlined />} onClick={handleRecipientQuery}>
                查询
              </Button>
            </>
          )}
          <Select
            value={filterStateFollow}
            onChange={(v) => setStateFollowFilter(v)}
            placeholder="跟进状态"
            allowClear
            className={styles.stateSelect}
            options={Object.entries(STATE_FOLLOW_MAP).map(([k, v]) => ({
              value: Number(k),
              label: v,
            }))}
          />
          <Button size="small" icon={<ReloadOutlined />} onClick={handleReset}>
            重置
          </Button>
        </div>
      </div>

      {/* 表格区域 */}
      <div className={styles.tableWrapper}>
        <div className={styles.tableCard}>
          <CustomerTable
            dataSource={customers}
            loading={loading}
            currentPage={currentPage}
            totalCount={totalCount}
            onPageChange={setPage}
            onRowClick={handleRowClick}
          />
        </div>
      </div>

      {/* 详情 / 编辑模态框 */}
      <CustomerDetailModal
        customer={selectedCustomer}
        open={modalOpen}
        onClose={handleModalClose}
        onUpdate={updateCustomerInfo}
        onViewHistory={handleViewHistory}
      />

      {/* 对接历史模态框 */}
      <HistoryChatModal
        open={historyOpen}
        phone={historyPhone}
        email={historyEmail}
        onClose={() => { setHistoryOpen(false); setHistoryPhone(''); setHistoryEmail(null); }}
      />
    </div>
  );
};

export default CustomerPage;
