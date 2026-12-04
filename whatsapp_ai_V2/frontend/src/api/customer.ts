import client from './client';
import type { ApiResponse, Customer, CustomerQuery, CustomerUpdateData } from '../types';

/**
 * 客户负责人摘要（Phase 3 · Task 3.14/3.15）
 * GET /internal/crm/owner_summary
 *
 * 只读；多负责人时 `owner_ambiguous=true` 且 `primary_owner` 为空，
 * 前端**不得自行猜测**负责人。
 */
export interface OwnerSummary {
  ok: boolean;
  reason: string;
  phone: string;
  phone_number: string;
  owners: string[];
  primary_owner: string;
  owner_ambiguous: boolean;
  ai_state: number;
  takeover: Record<string, unknown> | null;
  business_state: number | null;
  in_highsea: boolean;
}

export async function fetchOwnerSummary(
  phone: string,
  recipient = '',
): Promise<OwnerSummary> {
  const params: Record<string, string> = { phone_number: phone };
  if (recipient) params.recipient = recipient;
  const res = await client.get<OwnerSummary>('/internal/crm/owner_summary', { params });
  return res.data;
}

/**
 * 查询客户列表（分页 + 可选筛选）
 * GET /inquiry/customers?page=1&page_size=100&recipient=xxx&state_follow=0&search=xxx
 */
export async function fetchCustomerList(
  query: CustomerQuery,
): Promise<ApiResponse<Customer[]>> {
  const params: Record<string, string | number> = {
    page: query.page,
    page_size: query.page_size,
  };
  if (query.state_follow !== undefined) {
    params.state_follow = query.state_follow;
  }
  if (query.recipient) {
    params.recipient = query.recipient;
  }
  if (query.search) {
    params.search = query.search;
  }
  const res = await client.get<ApiResponse<Customer[]>>('/inquiry/customers', { params });
  return res.data;
}

/**
 * 更新客户信息
 * PUT /inquiry/customer/{id}
 */
export async function updateCustomer(
  id: number,
  data: CustomerUpdateData,
): Promise<{ status: string; message: string; updated: boolean }> {
  const res = await client.put<{ status: string; message: string; updated: boolean }>(
    `/inquiry/customer/${id}`,
    data,
  );
  return res.data;
}
