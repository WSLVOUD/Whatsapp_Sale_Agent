import client from './client';
import type { ApiResponse, Business, BusinessQuery, BusinessFormData, BusinessUpdateData } from '../types';

/** 新增商机 */
export async function createBusiness(data: BusinessFormData): Promise<ApiResponse<Business>> {
  const res = await client.post<ApiResponse<Business>>('/inquiry/business', data);
  return res.data;
}

/** 分页查询商机列表 */
export async function fetchBusinessList(query: BusinessQuery): Promise<ApiResponse<Business[]>> {
  const params: Record<string, string | number> = { page: query.page, page_size: query.page_size };
  if (query.recipient) params.recipient = query.recipient;
  if (query.state) params.state = query.state;
  if (query.search) params.search = query.search;
  const res = await client.get<ApiResponse<Business[]>>('/inquiry/businesses', { params });
  return res.data;
}

/** 更新商机 */
export async function updateBusiness(
  id: number,
  data: BusinessUpdateData,
): Promise<{ status: string; message: string; updated: boolean }> {
  const res = await client.put<{ status: string; message: string; updated: boolean }>(
    `/inquiry/business/${id}`,
    data,
  );
  return res.data;
}

/** 删除商机 */
export async function deleteBusiness(id: number): Promise<{ status: string; message: string }> {
  const res = await client.delete<{ status: string; message: string }>(`/inquiry/business/${id}`);
  return res.data;
}
