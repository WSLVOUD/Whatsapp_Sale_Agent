import client from './client';
import type { ApiResponse, PublicCustomer, PublicCustomerQuery, PublicCustomerUpdateData } from '../types';

/**
 * 查询公海客户列表（分页 + 可选筛选）
 * GET /inquiry/public-customers?page=1&page_size=100&search=xxx&recipient=xxx
 */
export async function fetchPublicCustomerList(
  query: PublicCustomerQuery,
): Promise<ApiResponse<PublicCustomer[]>> {
  const params: Record<string, string | number> = {
    page: query.page,
    page_size: query.page_size,
  };
  if (query.search) {
    params.search = query.search;
  }
  if (query.recipient) {
    params.recipient = query.recipient;
  }
  const res = await client.get<ApiResponse<PublicCustomer[]>>('/inquiry/public-customers', { params });
  return res.data;
}

/**
 * 更新公海客户信息
 * PUT /inquiry/public-customer/{id}
 */
export async function updatePublicCustomer(
  id: number,
  data: PublicCustomerUpdateData,
): Promise<{ status: string; message: string; updated: boolean }> {
  const res = await client.put<{ status: string; message: string; updated: boolean }>(
    `/inquiry/public-customer/${id}`,
    data,
  );
  return res.data;
}
