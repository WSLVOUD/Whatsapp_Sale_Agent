import { useEffect, useState } from 'react';
import { Button } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import { useClueStore, useAuthStore } from '../../stores';
import type { Clue } from '../../types';
import FilterBar from '../../components/FilterBar';
import ClueTable from './ClueTable';
import CreateClueModal from './CreateClueModal';
import ClueDetailModal from './ClueDetailModal';
import styles from './styles.module.css';


/**
 * 线索管理页面（容器组件）
 * 负责数据获取、状态管理、子组件协调。
 * 非管理员账号：隐藏负责人筛选栏，只能看到自己的记录。
 */
const CluePage: React.FC = () => {
  const {
    clues,
    loading,
    submitting,
    currentPage,
    totalCount,
    filterOwner,
    fetchClues,
    setFilter,
    setPage,
    submitCreate,
    updateClueInfo,
  } = useClueStore();
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === 'admin';

  const [createOpen, setCreateOpen] = useState(false);
  const [selectedClue, setSelectedClue] = useState<Clue | null>(null);
  const [detailOpen, setDetailOpen] = useState(false);

  useEffect(() => {
    fetchClues();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const handleQuery = (owner: string) => {
    setFilter(owner);
  };

  const handleReset = () => {
    setFilter('');
  };

  const handleRowClick = (clue: Clue) => {
    setSelectedClue(clue);
    setDetailOpen(true);
  };

  const handleDetailClose = () => {
    setDetailOpen(false);
    setSelectedClue(null);
  };

  return (
    <div className={styles.page}>
      {/* 顶部栏 */}
      <div className={styles.topBar}>
        <span className={styles.title}>线索管理</span>
        <div className={styles.topActions}>
          {isAdmin && <FilterBar value={filterOwner} onQuery={handleQuery} onReset={handleReset} />}
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
            新建线索
          </Button>
        </div>
      </div>

      {/* 表格区域 */}
      <div className={styles.tableWrapper}>
        <div className={styles.tableCard}>
          <ClueTable
            dataSource={clues}
            loading={loading}
            currentPage={currentPage}
            totalCount={totalCount}
            onPageChange={setPage}
            onRowClick={handleRowClick}
          />
        </div>
      </div>

      {/* 新建线索模态框 */}
      <CreateClueModal
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        onSubmit={submitCreate}
        submitting={submitting}
      />

      {/* 查看 / 编辑详情模态框 */}
      <ClueDetailModal
        clue={selectedClue}
        open={detailOpen}
        onClose={handleDetailClose}
        onUpdate={updateClueInfo}
      />
    </div>
  );
};

export default CluePage;
