/** 通用 API 响应包裹 */
export interface ApiResponse<T> {
  status: 'success' | 'error';
  data: T;
  detail?: string;
  page?: number;
  total_pages?: number;
  total_count?: number;
}

/** 分页结果 */
export interface PageResult<T> {
  items: T[];
  page: number;
  totalPages: number;
  totalCount: number;
}

/** 模块配置 */
export interface ModuleConfig {
  key: string;
  title: string;
  icon: string;
  hasCreate: boolean;
}
