import { useState } from 'react';
import { Form, Input, Button, message, Card } from 'antd';
import { UserOutlined, LockOutlined } from '@ant-design/icons';
import { useAuthStore } from '../../stores';
import styles from './styles.module.css';

/**
 * 登录页面
 * - 用户名 + 密码登录
 * - 登录成功自动存储 token 到 localStorage
 * - 同一设备下次访问自动登录
 */
const LoginPage: React.FC = () => {
  const [loading, setLoading] = useState(false);
  const login = useAuthStore((s) => s.login);

  const handleSubmit = async (values: { username: string; password: string }) => {
    setLoading(true);
    try {
      await login(values.username, values.password);
      message.success('登录成功');
    } catch {
      // 错误已在 axios 拦截器中处理（401 → 用户名或密码错误）
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className={styles.container}>
      <Card className={styles.card} bordered={false}>
        <div className={styles.header}>
          <div className={styles.logo}>⚛️</div>
          <h1 className={styles.title}>Isemc方舟</h1>
          <p className={styles.subtitle}>信息管理系统</p>
        </div>

        <Form
          name="login"
          size="large"
          onFinish={handleSubmit}
          autoComplete="off"
          initialValues={{ username: '', password: '' }}
        >
          <Form.Item
            name="username"
            rules={[{ required: true, message: '请输入用户名' }]}
          >
            <Input
              prefix={<UserOutlined style={{ color: '#94a3b8' }} />}
              placeholder="用户名"
            />
          </Form.Item>

          <Form.Item
            name="password"
            rules={[{ required: true, message: '请输入密码' }]}
          >
            <Input.Password
              prefix={<LockOutlined style={{ color: '#94a3b8' }} />}
              placeholder="密码"
            />
          </Form.Item>

          <Form.Item>
            <Button
              type="primary"
              htmlType="submit"
              loading={loading}
              block
              className={styles.loginBtn}
            >
              登 录
            </Button>
          </Form.Item>
        </Form>

        <p className={styles.footer}>
          同一设备下次自动登录 · 内部系统
        </p>
      </Card>
    </div>
  );
};

export default LoginPage;
