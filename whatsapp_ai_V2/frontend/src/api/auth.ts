import client from './client';
import type { LoginRequest, LoginResponse } from '../types';

/**
 * 用户名 + 密码登录
 * POST /api/login
 */
export async function login(data: LoginRequest): Promise<LoginResponse> {
  const res = await client.post<LoginResponse>('/api/login', data);
  return res.data;
}

/**
 * 用已有 token 获取当前用户（自动登录 / 续期）
 * GET /api/me
 */
export async function getMe(): Promise<LoginResponse> {
  const res = await client.get<LoginResponse>('/api/me');
  return res.data;
}
