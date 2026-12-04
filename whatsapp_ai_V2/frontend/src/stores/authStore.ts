import { create } from 'zustand';
import type { UserInfo } from '../types';
import { login as loginApi, getMe } from '../api';

/** 宇宙加载动画最短展示时间 (ms) */
const SPLASH_MIN_MS = 2200;

interface AuthState {
  user: UserInfo | null;
  token: string | null;
  isAuthenticated: boolean;
  loading: boolean;          // 正在检查自动登录
  cosmicSplash: boolean;     // 登录成功后的宇宙动画 splash

  login: (username: string, password: string) => Promise<void>;
  logout: () => void;
  tryAutoLogin: () => Promise<void>;
}

export const useAuthStore = create<AuthState>((set, get) => ({
  user: null,
  token: localStorage.getItem('token'),
  isAuthenticated: false,
  loading: true,
  cosmicSplash: false,

  /**
   * 用户名密码登录
   */
  login: async (username: string, password: string) => {
    const res = await loginApi({ username, password });
    localStorage.setItem('token', res.token);
    set({
      user: res.user,
      token: res.token,
      isAuthenticated: true,
      loading: false,
      cosmicSplash: true,
    });
    // 展示宇宙动画一小段时间后进入系统
    setTimeout(() => set({ cosmicSplash: false }), SPLASH_MIN_MS);
  },

  /**
   * 退出登录
   */
  logout: () => {
    localStorage.removeItem('token');
    set({
      user: null,
      token: null,
      isAuthenticated: false,
      loading: false,
      cosmicSplash: false,
    });
  },

  /**
   * 页面刷新 / 首次访问时尝试自动登录
   */
  tryAutoLogin: async () => {
    const token = get().token;
    if (!token) {
      set({ loading: false });
      return;
    }

    try {
      const res = await getMe();
      localStorage.setItem('token', res.token);
      // 自动登录（刷新页面）不展示 splash，直接进入
      set({
        user: res.user,
        token: res.token,
        isAuthenticated: true,
        loading: false,
        cosmicSplash: false,
      });
    } catch {
      localStorage.removeItem('token');
      set({
        user: null,
        token: null,
        isAuthenticated: false,
        loading: false,
      });
    }
  },
}));
