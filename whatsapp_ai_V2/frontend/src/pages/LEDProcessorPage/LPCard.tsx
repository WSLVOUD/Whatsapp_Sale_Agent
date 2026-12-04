import { Card, Typography } from 'antd';
import { AppstoreOutlined } from '@ant-design/icons';
import type { LPProduct } from '../../types';
import styles from './styles.module.css';

const { Text } = Typography;

interface Props { product: LPProduct; onClick: () => void; }

const LPCard: React.FC<Props> = ({ product, onClick }) => (
  <Card hoverable className={styles.productCard} onClick={onClick}>
    <div className={styles.cardIcon}>
      <AppstoreOutlined style={{ fontSize: 36, color: '#4f6ef7' }} />
    </div>
    <div className={styles.cardName}>{product.Item}</div>
    <div className={styles.cardType}>
      <Text type="secondary" style={{ fontSize: 12 }}>{product.Type}</Text>
    </div>
    <div className={styles.cardSpecs}>
      <Text type="secondary" style={{ fontSize: 12 }}>
        {Object.keys(product.Specs).length} 种规格可选
      </Text>
    </div>
  </Card>
);

export default LPCard;
