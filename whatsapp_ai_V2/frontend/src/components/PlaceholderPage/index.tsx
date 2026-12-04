import { Result } from 'antd';
import styles from './styles.module.css';

interface PlaceholderPageProps {
  title: string;
}

/**
 * 占位页面 —— 用于尚未开发的模块
 */
const PlaceholderPage: React.FC<PlaceholderPageProps> = ({ title }) => {
  return (
    <div className={styles.wrapper}>
      <Result
        icon={<span style={{ fontSize: 48 }}>🚧</span>}
        title={title}
        subTitle="该模块正在开发中，敬请期待..."
      />
    </div>
  );
};

export default PlaceholderPage;
