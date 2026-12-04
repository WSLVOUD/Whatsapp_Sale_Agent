import { useEffect } from 'react';
import { Select, Pagination, Spin, Empty, Breadcrumb, Badge, Button } from 'antd';
import { HomeOutlined, ShoppingCartOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { useLPStore } from '../../stores/lpStore';
import { useCartStore } from '../../stores/cartStore';
import LPCard from './LPCard';
import LPDetailModal from './LPDetailModal';
import styles from './styles.module.css';

const LPPage: React.FC = () => {
  const navigate = useNavigate();
  const cartCount = useCartStore((s) => s.totalItemCount());
  const {
    products, filterOptions, pagination, selectedType, loading,
    fetchProducts, fetchFilterOptions, setFilter, setPage, openDetail,
  } = useLPStore();

  useEffect(() => { fetchFilterOptions(); fetchProducts(); }, []); // eslint-disable-line

  const typeOptions = (filterOptions?.types ?? []).map((v) => ({ value: v, label: v }));

  return (
    <div className={styles.page}>
      <div className={styles.topBar}>
        <div className={styles.topLeft}>
          <Breadcrumb items={[
            { title: <a onClick={() => navigate('/products')}><HomeOutlined /> 产品管理</a> },
            { title: 'LED 处理器' },
          ]} />
          <span className={styles.title}>LED 处理器</span>
          {pagination && <span className={styles.count}>共 {(pagination as Record<string, number>).total} 款</span>}
        </div>
        <Badge count={cartCount} size="small" offset={[-2, 2]}>
          <Button icon={<ShoppingCartOutlined />} onClick={() => navigate('/cart')}>购物车</Button>
        </Badge>
      </div>

      <div className={styles.filterBar}>
        <div className={styles.filterRow}>
          <div className={styles.filterItem}>
            <span className={styles.filterLabel}>产品类型：</span>
            <Select allowClear placeholder="全部" style={{ minWidth: 280 }}
              value={selectedType} onChange={(val) => setFilter(val)}
              options={typeOptions}
              getPopupContainer={(trigger) => trigger.parentElement!}
            />
          </div>
        </div>
      </div>

      <div className={styles.content}>
        <Spin spinning={loading}>
          {products.length > 0 ? (
            <>
              <div className={styles.productGrid}>
                {products.map((p, i) => <LPCard key={i} product={p} onClick={() => openDetail(p.Type, p.Item)} />)}
              </div>
              {pagination && ((pagination as Record<string, number>).total_pages ?? 1) > 1 && (
                <div className={styles.paginationWrap}>
                  <Pagination
                    current={(pagination as Record<string, number>).page}
                    pageSize={(pagination as Record<string, number>).page_size ?? 12}
                    total={(pagination as Record<string, number>).total}
                    showSizeChanger={false} showQuickJumper
                    showTotal={(t, r) => `共 ${t} 条，第 ${r[0]}-${r[1]} 条`}
                    onChange={setPage}
                  />
                </div>
              )}
            </>
          ) : (!loading && <Empty description="暂无匹配的产品" className={styles.empty} />)}
        </Spin>
      </div>

      <LPDetailModal />
    </div>
  );
};

export default LPPage;
