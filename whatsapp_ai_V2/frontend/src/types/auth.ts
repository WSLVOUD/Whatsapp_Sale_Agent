/** 用户信息 */
export interface UserInfo {
  username: string;
  name: string;
  email?: string;
  whatsapp?: string;
  role?: string;   // admin / user
}

/** 登录请求 */
export interface LoginRequest {
  username: string;
  password: string;
}

/** 登录 / 自动登录响应 */
export interface LoginResponse {
  status: string;
  token: string;
  user: UserInfo;
}
