import { useEffect, useState } from 'react';
import { Input, Button, message } from 'antd';
import { SearchOutlined, ReloadOutlined } from '@ant-design/icons';
import { usePublicCustomerStore, useAuthStore } from '../../stores';
import { claimCustomer } from '../../api';
import type { PublicCustomer } from '../../types';
import PublicSeaTable from './PublicSeaTable';
import PublicSeaDetailModal from './PublicSeaDetailModal';
import HistoryChatModal from './HistoryChatModal';
import styles from './styles.module.css';

/**
 * 捞起后落地的跟进状态：1 = 激活客户。
 * 捞起是「把公海客户认领为自己的激活客户」，不是普通待跟进(0)。
 * 服务端对「公海 → 非公海」也会统一归一为 1，这里显式传值让请求本身可读。
 */
const CLAIM_TARGET_STATE = 1;

/**
 * 公海客户管理页面（容器组件）
 * - 搜索 / 筛选 / 分页
 * - 点击行 → 详情（编辑 / 捞起客户 / 对接历史）
 * - 捞起客户后刷新列表
 */
const PublicSeaPage: React.FC = () => {
  const {
    customers,
    loading,
    currentPage,
    totalCount,
    filterRecipient,
    filterSearch,
    fetchCustomers,
    setRecipientFilter,
    setSearchFilter,
    setPage,
    resetFilters,
    updateCustomerInfo,
  } = usePublicCustomerStore();
  const user = useAuthStore((s) => s.user);

  // 首次加载
  useEffect(() => {
    fetchCustomers();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // 本地筛选输入
  const [searchInput, setSearchInput] = useState(filterSearch);
  const [recipientInput, setRecipientInput] = useState(filterRecipient);

  // 详情/编辑模态框状态
  const [selectedCustomer, setSelectedCustomer] = useState<PublicCustomer | null>(null);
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

  const handleRowClick = (customer: PublicCustomer) => {
    setSelectedCustomer(customer);
    setModalOpen(true);
  };

  const handleModalClose = () => {
    setModalOpen(false);
    setSelectedCustomer(null);
  };

  /** 捞起客户：调 API → 刷新列表 → 关闭详情 */
  const handleClaim = async (customer: PublicCustomer) => {
    if (!user) return;
    try {
      const res = await claimCustomer(customer.phone_number, CLAIM_TARGET_STATE, user.name);
      message.success(res.response || '捞起成功');
      fetchCustomers();
      handleModalClose();
    } catch {
      // 错误已在拦截器处理
    }
  };

  /** 查看对接历史：打开 HistoryChatModal */
  const handleViewHistory = (phone: string, email: string | null) => {
    setHistoryPhone(phone);
    setHistoryEmail(email);
    setHistoryOpen(true);
  };

  return (
    <div className={styles.page}>
      {/* 顶部栏 */}
      <div className={styles.topBar}>
        <span className={styles.title}>公海客户</span>
        <div className={styles.topActions}>
          <Input.Search
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            onSearch={handleSearch}
            placeholder="搜索手机号或客户名"
            className={styles.searchInput}
            allowClear
          />
          <Input
            value={recipientInput}
            onChange={(e) => setRecipientInput(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && handleRecipientQuery()}
            placeholder="输入前负责人"
            className={styles.recipientInput}
            allowClear
          />
          <Button type="default" size="small" icon={<SearchOutlined />} onClick={handleRecipientQuery}>
            查询
          </Button>
          <Button size="small" icon={<ReloadOutlined />} onClick={handleReset}>
            重置
          </Button>
        </div>
      </div>

      {/* 表格区域 */}
      <div className={styles.tableWrapper}>
        <div className={styles.tableCard}>
          <PublicSeaTable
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
      <PublicSeaDetailModal
        customer={selectedCustomer}
        open={modalOpen}
        onClose={handleModalClose}
        onUpdate={updateCustomerInfo}
        onClaim={handleClaim}
        onViewHistory={handleViewHistory}
      />

      {/* 对接历史 → 聊天记录 / 邮件模态框 */}
      <HistoryChatModal
        open={historyOpen}
        phone={historyPhone}
        email={historyEmail}
        onClose={() => { setHistoryOpen(false); setHistoryPhone(''); setHistoryEmail(null); }}
      />
    </div>
  );
};

export default PublicSeaPage;
