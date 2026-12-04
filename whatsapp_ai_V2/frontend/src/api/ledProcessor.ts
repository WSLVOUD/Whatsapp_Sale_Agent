import client from './client';
import type { LPProduct, LPFilterOptions, ProductApiResponse } from '../types';

export async function fetchLPProducts(type?: string, page = 1, pageSize = 12) {
  const params: Record<string, string | number> = { page, page_size: pageSize };
  if (type) params.type = type;
  const res = await client.get('/inquiry/led_processor_products', { params });
  return res.data as ProductApiResponse<{ list: LPProduct[]; pagination: Record<string, unknown> }>;
}

export async function fetchLPFilterOptions() {
  const res = await client.get('/inquiry/led_processor_products/filters');
  return res.data as ProductApiResponse<LPFilterOptions>;
}

export async function fetchLPProductDetail(type: string, item: string) {
  const res = await client.get('/inquiry/led_processor_products/detail', {
    params: { lp_type: type, item },
  });
  return res.data as ProductApiResponse<LPProduct>;
}
