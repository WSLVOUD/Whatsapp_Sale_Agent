import { useEffect } from 'react';
import { Select, Pagination, Spin, Empty, Breadcrumb, Badge, Button } from 'antd';
import { HomeOutlined, ShoppingCartOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { useLCDStore } from '../../stores/lcdStore';
import { useCartStore } from '../../stores/cartStore';
import LCDProductCard from './LCDProductCard';
import LCDProductDetailModal from './LCDProductDetailModal';
import styles from './styles.module.css';

/** category 中文映射 */
const CATEGORY_LABELS: Record<string, string> = {
  screen: '屏幕',
  bracket: '支架',
  others: '其他',
};

/**
 * LCD 产品列表页面
 */
const LCDProductPage: React.FC = () => {
  const navigate = useNavigate();
  const cartCount = useCartStore((s) => s.totalItemCount());
  const {
    products,
    filterOptions,
    pagination,
    selectedCategory,
    selectedType,
    loading,
    fetchProducts,
    fetchFilterOptions,
    setFilter,
    setPage,
    openDetail,
  } = useLCDStore();

  useEffect(() => {
    fetchFilterOptions();
    fetchProducts();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // category 选项
  const categoryOptions = (filterOptions?.categories ?? []).map((v) => ({
    value: v,
    label: CATEGORY_LABELS[v] ?? v,
  }));

  // type 选项 —— 级联：根据当前选中的 category 显示对应小类
  const availableTypes = selectedCategory
    ? (filterOptions?.types_by_category?.[selectedCategory] ?? [])
    : [];
  const typeOptions = availableTypes.map((v) => ({
    value: v,
    label: v,
  }));

  return (
    <div className={styles.page}>
      {/* 顶部栏 */}
      <div className={styles.topBar}>
        <div className={styles.topLeft}>
          <Breadcrumb
            items={[
              {
                title: (
                  <a onClick={() => navigate('/products')}>
                    <HomeOutlined /> 产品管理
                  </a>
                ),
              },
              { title: 'LCD 产品' },
            ]}
          />
          <span className={styles.title}>LCD 产品</span>
          {pagination && (
            <span className={styles.count}>
              共 {pagination.total} 款产品
            </span>
          )}
        </div>
        <Badge count={cartCount} size="small" offset={[-2, 2]}>
          <Button icon={<ShoppingCartOutlined />} onClick={() => navigate('/cart')}>
            购物车
          </Button>
        </Badge>
      </div>

      {/* 筛选栏 */}
      <div className={styles.filterBar}>
        <div className={styles.filterRow}>
          <div className={styles.filterItem}>
            <span className={styles.filterLabel}>产品大类：</span>
            <Select
              allowClear
              placeholder="全部"
              style={{ minWidth: 120 }}
              value={selectedCategory}
              onChange={(val) => setFilter('category', val)}
              options={categoryOptions}
              getPopupContainer={(trigger) => trigger.parentElement!}
            />
          </div>
          <div className={styles.filterItem}>
            <span className={styles.filterLabel}>产品小类：</span>
            <Select
              allowClear
              placeholder={selectedCategory ? '全部' : '请先选择大类'}
              style={{ minWidth: 200 }}
              value={selectedType}
              onChange={(val) => setFilter('type', val)}
              options={typeOptions}
              disabled={!selectedCategory}
              getPopupContainer={(trigger) => trigger.parentElement!}
            />
          </div>
        </div>
      </div>

      {/* 产品卡片区域 */}
      <div className={styles.content}>
        <Spin spinning={loading} tip="加载中…">
          {products.length > 0 ? (
            <>
              <div className={styles.productGrid}>
                {products.map((product, idx) => (
                  <LCDProductCard
                    key={product.Model || idx}
                    product={product}
                    onClick={() => openDetail(product.Model)}
                  />
                ))}
              </div>

              {pagination && pagination.total_pages > 1 && (
                <div className={styles.paginationWrap}>
                  <Pagination
                    current={pagination.page}
                    pageSize={pagination.page_size}
                    total={pagination.total}
                    showSizeChanger={false}
                    showQuickJumper
                    showTotal={(total, range) => `共 ${total} 条，第 ${range[0]}-${range[1]} 条`}
                    onChange={setPage}
                  />
                </div>
              )}
            </>
          ) : (
            !loading && <Empty description="暂无匹配的产品" className={styles.empty} />
          )}
        </Spin>
      </div>

      {/* 产品详情弹窗 */}
      <LCDProductDetailModal />
    </div>
  );
};

export default LCDProductPage;
