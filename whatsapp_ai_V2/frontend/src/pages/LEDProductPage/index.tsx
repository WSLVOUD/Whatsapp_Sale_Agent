import { useEffect } from 'react';
import { Select, Pagination, Spin, Empty, Breadcrumb, Badge, Button } from 'antd';
import { HomeOutlined, ShoppingCartOutlined } from '@ant-design/icons';
import { useNavigate } from 'react-router-dom';
import { useProductStore } from '../../stores/productStore';
import { useCartStore } from '../../stores/cartStore';
import LEDProductCard from './LEDProductCard';
import LEDProductDetailModal from './LEDProductDetailModal';
import styles from './styles.module.css';

/** 筛选维度中文标签 */
const FILTER_LABELS: Record<string, string> = {
  performance: '性能选择',
  in_out: '室内/外',
  type: '类型',
};

/** 筛选值中文映射 */
const FILTER_VALUE_LABELS: Record<string, Record<string, string>> = {
  in_out: { indoor: '室内', outdoor: '户外' },
  type: { fixed: '固定安装', rental: '租赁' },
};

/** 获取筛选值的显示文字 */
const getFilterDisplay = (key: string, value: string): string => {
  return FILTER_VALUE_LABELS[key]?.[value] ?? value;
};

/**
 * LED 产品列表页面
 * 购物网站风格：顶部筛选栏 + 产品卡片网格 + 分页
 */
const LEDProductPage: React.FC = () => {
  const navigate = useNavigate();
  const cartCount = useCartStore((s) => s.totalItemCount());
  const {
    products,
    filterOptions,
    pagination,
    selectedPerformance,
    selectedInOut,
    selectedType,
    loading,
    fetchProducts,
    fetchFilterOptions,
    setFilter,
    setPage,
    openDetail,
  } = useProductStore();

  useEffect(() => {
    fetchFilterOptions();
    fetchProducts();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  /** 构建 Select 选项 */
  const buildOptions = (key: 'performances' | 'in_outs' | 'types') => {
    const rawOptions = filterOptions?.[key] ?? [];
    const filterKey = key === 'performances' ? 'performance' : key === 'in_outs' ? 'in_out' : 'type';
    return rawOptions.map((v) => ({
      value: v,
      label: getFilterDisplay(filterKey, v),
    }));
  };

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
              { title: 'LED 产品' },
            ]}
          />
          <span className={styles.title}>LED 产品</span>
          {pagination && (
            <span className={styles.count}>
              共 {pagination.total} 款产品
            </span>
          )}
          <Badge count={cartCount} size="small" offset={[-2, 2]}>
            <Button
              icon={<ShoppingCartOutlined />}
              onClick={() => navigate('/cart')}
            >
              购物车
            </Button>
          </Badge>
        </div>
      </div>

      {/* 筛选栏 */}
      <div className={styles.filterBar}>
        <div className={styles.filterRow}>
          {(['performance', 'in_out', 'type'] as const).map((key) => {
            const storeKey = key === 'performance' ? 'performances' : key === 'in_out' ? 'in_outs' : 'types';
            const selectedValue =
              key === 'performance'
                ? selectedPerformance
                : key === 'in_out'
                  ? selectedInOut
                  : selectedType;

            return (
              <div className={styles.filterItem} key={key}>
                <span className={styles.filterLabel}>{FILTER_LABELS[key]}：</span>
                <Select
                  allowClear
                  placeholder="全部"
                  style={{ minWidth: 140 }}
                  value={selectedValue}
                  onChange={(val) => setFilter(key, val)}
                  options={buildOptions(storeKey)}
                  getPopupContainer={(trigger) => trigger.parentElement!}
                />
              </div>
            );
          })}
        </div>
      </div>

      {/* 产品卡片区域 */}
      <div className={styles.content}>
        <Spin spinning={loading} tip="加载中…">
          {products.length > 0 ? (
            <>
              <div className={styles.productGrid}>
                {products.map((product) => (
                  <LEDProductCard
                    key={product.id}
                    product={product}
                    onClick={() => openDetail(product.model)}
                  />
                ))}
              </div>

              {/* 分页 */}
              {pagination && pagination.total_pages > 1 && (
                <div className={styles.paginationWrap}>
                  <Pagination
                    current={pagination.page}
                    pageSize={pagination.page_size}
                    total={pagination.total}
                    showSizeChanger={false}
                    showQuickJumper
                    showTotal={(total, range) =>
                      `共 ${total} 条，第 ${range[0]}-${range[1]} 条`
                    }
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
      <LEDProductDetailModal />
    </div>
  );
};

export default LEDProductPage;
