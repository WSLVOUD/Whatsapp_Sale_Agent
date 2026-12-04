import { useNavigate } from 'react-router-dom';
import { Card, Row, Col } from 'antd';
import {
  AppstoreOutlined,
  LaptopOutlined,
  ControlOutlined,
  MonitorOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import styles from './styles.module.css';

/** 产品大类配置 */
const CATEGORIES = [
  {
    key: 'led',
    title: 'LED 产品',
    desc: '室内/户外 LED 显示屏，包含固定安装与租赁系列',
    icon: <AppstoreOutlined style={{ fontSize: 48, color: '#4f6ef7' }} />,
    path: '/products/led',
    available: true,
  },
  {
    key: 'lcd',
    title: 'LCD 产品',
    desc: '液晶拼接屏、广告机、支架、配件等 LCD 显示产品',
    icon: <LaptopOutlined style={{ fontSize: 48, color: '#4f6ef7' }} />,
    path: '/products/lcd',
    available: true,
  },

  {
    key: 'ds',
    title: '数字标牌',
    desc: '室内/户外数字标牌、叫号系统、透明 OLED 等',
    icon: <MonitorOutlined style={{ fontSize: 48, color: '#4f6ef7' }} />,
    path: '/products/ds',
    available: true,
  },
  {
    key: 'controller',
    title: '控制器产品',
    desc: 'NP AVOIP、VK Modular、Matrix产品',
    icon: <ControlOutlined style={{ fontSize: 48, color: '#4f6ef7' }} />,
    path: '/products/controller',
    available: true,
  },
  {
    key: 'lp',
    title: 'LED 处理器',
    desc: 'Nova Star、Huidu、Color Light、VKH 等视频处理器',
    icon: <ThunderboltOutlined style={{ fontSize: 48, color: '#4f6ef7' }} />,
    path: '/products/lp',
    available: true,
  },
];

/**
 * 产品大类选择页面
 * 点击进入对应的产品分类主页
 */
const ProductHubPage: React.FC = () => {
  const navigate = useNavigate();

  return (
    <div className={styles.page}>
      <div className={styles.topBar}>
        <span className={styles.title}>产品管理</span>
      </div>

      <div className={styles.content}>
        <Row gutter={[24, 24]} className={styles.row}>
          {CATEGORIES.map((cat) => (
            <Col key={cat.key} xs={24} sm={12} lg={8}>
              <Card
                hoverable={cat.available}
                className={styles.categoryCard}
                style={{ opacity: cat.available ? 1 : 0.55, cursor: cat.available ? 'pointer' : 'not-allowed' }}
                onClick={() => cat.available && navigate(cat.path)}
              >
                <div className={styles.cardBody}>
                  <div className={styles.iconWrap}>{cat.icon}</div>
                  <div className={styles.cardTitle}>
                    {cat.title}
                    {!cat.available && (
                      <span className={styles.comingSoon}>即将上线</span>
                    )}
                  </div>
                  <div className={styles.cardDesc}>{cat.desc}</div>
                </div>
              </Card>
            </Col>
          ))}
        </Row>
      </div>
    </div>
  );
};

export default ProductHubPage;
