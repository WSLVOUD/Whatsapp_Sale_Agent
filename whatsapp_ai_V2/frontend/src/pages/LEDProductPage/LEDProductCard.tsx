import { Card, Tag, Typography } from 'antd';
import type { LEDProduct } from '../../types';
import styles from './styles.module.css';

const { Text } = Typography;

interface LEDProductCardProps {
  product: LEDProduct;
  onClick: () => void;
}

/** 室内/外 + 类型 中文映射 */
const IN_OUT_MAP: Record<string, string> = {
  indoor: '室内',
  outdoor: '户外',
};
const TYPE_MAP: Record<string, string> = {
  fixed: '固定安装',
  rental: '租赁',
};

/**
 * LED 产品卡片组件
 * 展示产品型号、关键参数、价格
 */
const LEDProductCard: React.FC<LEDProductCardProps> = ({ product, onClick }) => {
  return (
    <Card
      hoverable
      className={styles.productCard}
      onClick={onClick}
      styles={{ body: { padding: '16px' } }}
    >
      {/* 产品型号 */}
      <div className={styles.cardModel}>{product.model}</div>

      {/* 标签行 */}
      <div className={styles.cardTags}>
        <Tag color="blue">{product.performance}</Tag>
        <Tag color={product.in_out === 'indoor' ? 'green' : 'orange'}>
          {IN_OUT_MAP[product.in_out] ?? product.in_out}
        </Tag>
        <Tag>{TYPE_MAP[product.type] ?? product.type}</Tag>
      </div>

      {/* 核心参数 */}
      <div className={styles.cardSpecs}>
        <div className={styles.specRow}>
          <span className={styles.specLabel}>点间距</span>
          <span className={styles.specValue}>{product.pixel_pitch}</span>
        </div>
        <div className={styles.specRow}>
          <span className={styles.specLabel}>箱体尺寸</span>
          <span className={styles.specValue}>{product.cabinets_size}</span>
        </div>
      </div>

      {/* 价格 */}
      <div className={styles.cardPrice}>
        <Text type="secondary" style={{ fontSize: 12 }}>
          参考价 (USD/sqm)
        </Text>
        <div className={styles.priceValue}>
          <span className={styles.priceSymbol}>$</span>
          {product.usd_sqm_ex.toLocaleString('en-US', {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
          })}
        </div>
      </div>
    </Card>
  );
};

export default LEDProductCard;
