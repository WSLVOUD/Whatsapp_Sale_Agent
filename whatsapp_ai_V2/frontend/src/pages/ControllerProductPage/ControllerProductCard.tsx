import { Card, Tag, Typography } from 'antd';
import { ControlOutlined } from '@ant-design/icons';
import type { ControllerProduct } from '../../types';
import styles from './styles.module.css';

const { Text } = Typography;

interface Props {
  product: ControllerProduct;
  onClick: () => void;
}

const ControllerProductCard: React.FC<Props> = ({ product, onClick }) => (
  <Card hoverable className={styles.productCard} onClick={onClick}>
    <div className={styles.cardIcon}>
      <ControlOutlined style={{ fontSize: 32, color: '#4f6ef7' }} />
    </div>
    <div className={styles.cardName}>{product.Item}</div>
    <div className={styles.cardModel}>{product.Model}</div>
    <div className={styles.cardTags}>
      <Tag color="purple">{product.type}</Tag>
    </div>
    <div className={styles.cardPrice}>
      <Text type="secondary" style={{ fontSize: 12 }}>FOB Price</Text>
      <div className={styles.priceValue}>
        <span className={styles.priceSymbol}>$</span>
        {product.FOB_Price.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
      </div>
    </div>
  </Card>
);

export default ControllerProductCard;
