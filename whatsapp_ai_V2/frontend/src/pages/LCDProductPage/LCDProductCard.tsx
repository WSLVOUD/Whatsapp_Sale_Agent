import { Card, Tag, Typography } from 'antd';
import { PictureOutlined } from '@ant-design/icons';
import type { LCDProduct } from '../../types';
import AuthImage from '../../components/AuthImage';
import styles from './styles.module.css';

const { Text } = Typography;

interface LCDProductCardProps {
  product: LCDProduct;
  onClick: () => void;
}

/** category 中文映射 */
const CATEGORY_LABELS: Record<string, string> = {
  screen: '屏幕',
  bracket: '支架',
  others: '其他',
};

/**
 * LCD 产品卡片
 */
const LCDProductCard: React.FC<LCDProductCardProps> = ({ product, onClick }) => {
  const displayName = product.Item || product.Model;
  const hasPicture = !!product.Picture;

  return (
    <Card hoverable className={styles.productCard} onClick={onClick}>
      {/* 图片区 */}
      <div className={styles.cardImage}>
        {hasPicture ? (
          <AuthImage
            picturePath={product.Picture!}
            alt={displayName}
          />
        ) : (
          <div className={styles.imgPlaceholder}>
            <PictureOutlined style={{ fontSize: 36, color: '#cbd5e1' }} />
          </div>
        )}
      </div>

      {/* 产品名称 */}
      <div className={styles.cardName}>{displayName}</div>

      {/* 型号 */}
      <div className={styles.cardModel}>{product.Model}</div>

      {/* 标签 */}
      <div className={styles.cardTags}>
        <Tag color="blue">{CATEGORY_LABELS[product.category] ?? product.category}</Tag>
        {product.Size && <Tag>{product.Size}</Tag>}
      </div>

      {/* 价格 */}
      <div className={styles.cardPrice}>
        <Text type="secondary" style={{ fontSize: 12 }}>FOB Price</Text>
        <div className={styles.priceValue}>
          <span className={styles.priceSymbol}>$</span>
          {product.FOB_Price.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
        </div>
      </div>
    </Card>
  );
};

export default LCDProductCard;
