import { useNavigate, useLocation } from 'react-router-dom';
import { Menu, Button, Tooltip, Tag } from 'antd';
import { LogoutOutlined } from '@ant-design/icons';
import type { MenuProps } from 'antd';
import { MODULE_CONFIG } from '../../constants';
import { useAuthStore } from '../../stores';
import styles from './styles.module.css';

interface SidebarProps {
  collapsed: boolean;
}

/** 管理员用户名，UI 上做名称区分 */

/**
 * 侧边栏导航组件
 * - 根据 MODULE_CONFIG 渲染菜单项
 * - 底部展示当前登录用户姓名 + 退出按钮
 * - 管理员 (Noah) 有特殊标识
 */
const Sidebar: React.FC<SidebarProps> = ({ collapsed }) => {
  const navigate = useNavigate();
  const location = useLocation();
  const { user, logout } = useAuthStore();

  // 外部链接：跳转到 6003 的「客户跟进工作台」
  const EXTERNAL_CRM_KEY = '__external_crm';

  const menuItems: MenuProps['items'] = [
    ...Object.values(MODULE_CONFIG).map((mod) => ({
      key: `/${mod.key}`,
      icon: <span style={{ fontSize: 16 }}>{mod.icon}</span>,
      label: mod.title,
    })),
    { type: 'divider' as const },
    {
      key: EXTERNAL_CRM_KEY,
      icon: <span style={{ fontSize: 16 }}>💬</span>,
      label: '客户工作台',
    },
  ];

  const selectedKey = `/${Object.keys(MODULE_CONFIG).find(
    (k) => location.pathname.startsWith(`/${k}`),
  ) ?? 'clue'}`;

  const isAdmin = user?.role === 'admin';

  const handleLogout = () => {
    logout();
    navigate('/');
  };

  return (
    <div className={styles.sidebar}>
      <div className={styles.logo}>
        {collapsed ? '⚛️' : '⚛️ Isemc方舟'}
      </div>
      <Menu
        theme="dark"
        mode="inline"
        selectedKeys={[selectedKey]}
        items={menuItems}
        onClick={({ key }) => {
          if (key === EXTERNAL_CRM_KEY) {
            // 新标签页打开 6003（客户跟进管理）
            window.open(
              `${window.location.protocol}//${window.location.hostname}:6003`,
              '_blank',
            );
            return;
          }
          navigate(key);
        }}
        className={styles.menu}
      />

      {/* 底部用户信息区 */}
      <div className={styles.userArea}>
        {!collapsed && (
          <div className={styles.userInfo}>
            <span className={styles.userName}>
              {user?.name ?? '-'}
            </span>
            {isAdmin && (
              <Tag color="gold" style={{ fontSize: 10, lineHeight: '16px', marginLeft: 6 }}>
                管理员
              </Tag>
            )}
          </div>
        )}
        <Tooltip title={collapsed ? `${user?.name ?? '-'} - 退出登录` : '退出登录'}>
          <Button
            type="text"
            icon={<LogoutOutlined />}
            onClick={handleLogout}
            className={styles.logoutBtn}
            block={!collapsed}
          >
            {!collapsed && '退出登录'}
          </Button>
        </Tooltip>
      </div>
    </div>
  );
};

export default Sidebar;
