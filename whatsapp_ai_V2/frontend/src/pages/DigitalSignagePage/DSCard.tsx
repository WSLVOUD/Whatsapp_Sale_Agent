import { Card, Typography } from 'antd';
import type { DSProduct } from '../../types';
import AuthImage from '../../components/AuthImage';
import styles from './styles.module.css';

const { Text } = Typography;

interface Props { product: DSProduct; onClick: () => void; }
const DSCard: React.FC<Props> = ({ product, onClick }) => (
  <Card hoverable className={styles.productCard} onClick={onClick}>
    <div className={styles.cardImage}>
      {product.Picture ? (
        <AuthImage picturePath={product.Picture} alt={product.Type} />
      ) : (
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: '100%', color: '#cbd5e1', fontSize: 28 }}>📺</div>
      )}
    </div>
    <div className={styles.cardName}>{product.Type}</div>
    <div className={styles.cardSpecs}>
      <Text type="secondary" style={{ fontSize: 12 }}>
        {Object.keys(product.Specs).length} 种规格可选
      </Text>
    </div>
  </Card>
);

export default DSCard;
