import { useEffect } from 'react';
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import { ConfigProvider, App as AntApp } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { useAuthStore } from './stores';
import AppLayout from './components/AppLayout';
import LoginPage from './pages/LoginPage';
import CluePage from './pages/CluePage';
import CustomerPage from './pages/CustomerPage';
import BusinessPage from './pages/BusinessPage';
import PublicSeaPage from './pages/PublicSeaPage';
import ProductHubPage from './pages/ProductHubPage';
import LEDProductPage from './pages/LEDProductPage';
import LCDProductPage from './pages/LCDProductPage';
import ControllerProductPage from './pages/ControllerProductPage';
import DigitalSignagePage from './pages/DigitalSignagePage';
import LEDProcessorPage from './pages/LEDProcessorPage';
import EmailPage from './pages/EmailPage';
import CartPage from './pages/CartPage';
import CosmicLoading from './components/CosmicLoading';
import PlaceholderPage from './components/PlaceholderPage';

/**
 * 认证后的路由
 */
const AuthenticatedRoutes: React.FC = () => (
  <Routes>
    <Route element={<AppLayout />}>
      <Route path="/" element={<Navigate to="/clue" replace />} />
      <Route path="/clue" element={<CluePage />} />
      <Route path="/customer" element={<CustomerPage />} />
      <Route path="/public" element={<PublicSeaPage />} />
      <Route path="/opportunity" element={<BusinessPage />} />
      <Route path="/order" element={<PlaceholderPage title="订单管理" />} />
      <Route path="/products" element={<ProductHubPage />} />
      <Route path="/products/led" element={<LEDProductPage />} />
      <Route path="/products/lcd" element={<LCDProductPage />} />
      <Route path="/products/controller" element={<ControllerProductPage />} />
      <Route path="/products/ds" element={<DigitalSignagePage />} />
      <Route path="/products/lp" element={<LEDProcessorPage />} />
      <Route path="/email" element={<EmailPage />} />
      <Route path="/cart" element={<CartPage />} />
    </Route>
  </Routes>
);

/**
 * 根组件
 * - 首次加载时尝试自动登录（从 localStorage token）
 * - 未登录 → 显示登录页
 * - 已登录 → 显示主应用（侧边栏 + 内容区）
 */
const App: React.FC = () => {
  const { isAuthenticated, loading, cosmicSplash, tryAutoLogin } = useAuthStore();

  useEffect(() => {
    tryAutoLogin();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: '#4f6ef7',
          borderRadius: 6,
          fontFamily:
            '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", "Helvetica Neue", Arial, sans-serif',
        },
        components: {
          Layout: {
            siderBg: '#1e293b',
          },
          Menu: {
            darkItemBg: '#1e293b',
            darkItemSelectedBg: 'rgba(79, 110, 247, 0.15)',
            darkItemSelectedColor: '#fff',
            darkItemHoverBg: '#334155',
          },
        },
      }}
    >
      <AntApp>
        <BrowserRouter>
          {loading || cosmicSplash ? (
            <CosmicLoading />
          ) : isAuthenticated ? (
            <AuthenticatedRoutes />
          ) : (
            <Routes>
              <Route path="*" element={<LoginPage />} />
            </Routes>
          )}
        </BrowserRouter>
      </AntApp>
    </ConfigProvider>
  );
};

export default App;
