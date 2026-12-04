import client from './client';
import type { DSProduct, DSFilterOptions, ProductApiResponse } from '../types';

export async function fetchDSProducts(
  type?: string, page = 1, pageSize = 12,
): Promise<ProductApiResponse<{ list: DSProduct[]; pagination: Record<string, unknown> }>> {
  const params: Record<string, string | number> = { page, page_size: pageSize };
  if (type) params.type = type;
  const res = await client.get('/inquiry/digital_signage_products', { params });
  return res.data;
}

export async function fetchDSFilterOptions(): Promise<ProductApiResponse<DSFilterOptions>> {
  const res = await client.get('/inquiry/digital_signage_products/filters');
  return res.data;
}

export async function fetchDSProductDetail(type: string): Promise<ProductApiResponse<DSProduct>> {
  const res = await client.get('/inquiry/digital_signage_products/detail', {
    params: { ds_type: type },
  });
  return res.data;
}
