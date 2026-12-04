import client from './client';
import type {
  ControllerProduct,
  ControllerProductQuery,
  ControllerFilterOptions,
  ProductApiResponse,
} from '../types';

export async function fetchControllerProducts(
  query: ControllerProductQuery,
): Promise<ProductApiResponse<{ list: ControllerProduct[]; pagination: Record<string, unknown>; filters: Record<string, unknown> }>> {
  const params: Record<string, string | number> = { page: query.page, page_size: query.page_size };
  if (query.type) params.type = query.type;
  const res = await client.get('/inquiry/controller_products', { params });
  return res.data;
}

export async function fetchControllerFilterOptions(): Promise<
  ProductApiResponse<ControllerFilterOptions>
> {
  const res = await client.get('/inquiry/controller_products/filters');
  return res.data;
}

export async function fetchControllerProductDetail(
  model: string,
): Promise<ProductApiResponse<ControllerProduct>> {
  const res = await client.get(
    `/inquiry/controller_products/${encodeURIComponent(model)}`,
  );
  return res.data;
}
