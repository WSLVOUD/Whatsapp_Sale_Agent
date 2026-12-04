import axios from 'axios';
import { message } from 'antd';
import { API_BASE, API_TIMEOUT } from './config';

/** 创建统一的 axios 实例 */
const client = axios.create({
  baseURL: API_BASE,
  timeout: API_TIMEOUT,
  headers: { 'Content-Type': 'application/json' },
});

// ---- 请求拦截器：注入 token ----
client.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('token');
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  },
  (error) => Promise.reject(error),
);

// ---- 响应拦截器：统一错误处理 ----
client.interceptors.response.use(
  (response) => {
    const json = response.data;
    // 业务层错误
    if (json && json.status === 'error') {
      message.error(json.detail || '请求失败');
      return Promise.reject(new Error(json.detail || '请求失败'));
    }
    return response;
  },
  (error) => {
    if (error.response) {
      const status = error.response.status;
      const detail = error.response.data?.detail;
      // 如果请求标记了 silent，跳过全局错误提示，由调用方自行处理
      const silent = (error.config as Record<string, unknown>)?.silent;
      if (!silent) {
        switch (status) {
          case 401:
            localStorage.removeItem('token');
            import('../stores/authStore').then(({ useAuthStore }) => {
              useAuthStore.getState().logout();
            });
            message.error(detail || '登录已过期，请重新登录');
            break;
          case 403:
            message.error('没有权限执行此操作');
            break;
          case 404:
            message.error('请求的资源不存在');
            break;
          case 500:
            message.error(detail || '服务器内部错误');
            break;
          default:
            message.error(detail || `请求失败 (${status})`);
        }
      }
    } else if (error.request) {
      message.error('网络连接失败，请检查网络');
    } else {
      message.error(error.message || '请求出错');
    }
    return Promise.reject(error);
  },
);

export default client;
