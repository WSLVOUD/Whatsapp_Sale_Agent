import { useState } from 'react';
import { Outlet } from 'react-router-dom';
import { Layout } from 'antd';
import Sidebar from '../Sidebar';
import AiAlertBadge from '../AiAlertBadge';
import styles from './styles.module.css';

const { Sider, Content } = Layout;

/**
 * 应用外层布局：左侧侧边栏 + 右侧内容区
 * 使用 React Router 的 <Outlet> 渲染子路由页面
 */
const AppLayout: React.FC = () => {
  const [collapsed, setCollapsed] = useState(false);

  return (
    <Layout className={styles.layout}>
      <Sider
        collapsible
        collapsed={collapsed}
        onCollapse={setCollapsed}
        width={200}
        collapsedWidth={60}
        className={styles.sider}
        breakpoint="md"
      >
        <Sidebar collapsed={collapsed} />
      </Sider>
      <Layout>
        <Content className={styles.content}>
          <Outlet />
        </Content>
      </Layout>
      {/* AI 提醒悬浮按钮（右下角，带未处理数量角标） */}
      <AiAlertBadge />
    </Layout>
  );
};

export default AppLayout;
