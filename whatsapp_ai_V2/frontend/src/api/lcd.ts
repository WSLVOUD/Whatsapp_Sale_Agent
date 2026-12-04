import client from './client';
import type {
  LCDProduct,
  LCDProductQuery,
  LCDProductListData,
  LCDFilterOptions,
  ProductApiResponse,
} from '../types';

/**
 * 获取 LCD 产品列表（分页 + 筛选）
 * GET /inquiry/lcd_products
 */
export async function fetchLCDProducts(
  query: LCDProductQuery,
): Promise<ProductApiResponse<LCDProductListData>> {
  const params: Record<string, string | number> = {
    page: query.page,
    page_size: query.page_size,
  };
  if (query.category) params.category = query.category;
  if (query.type) params.type = query.type;

  const res = await client.get<ProductApiResponse<LCDProductListData>>(
    '/inquiry/lcd_products',
    { params },
  );
  return res.data;
}

/**
 * 获取 LCD 产品筛选选项
 * GET /inquiry/lcd_products/filters
 */
export async function fetchLCDFilterOptions(): Promise<
  ProductApiResponse<LCDFilterOptions>
> {
  const res = await client.get<ProductApiResponse<LCDFilterOptions>>(
    '/inquiry/lcd_products/filters',
  );
  return res.data;
}

/**
 * 获取单个 LCD 产品详情
 * GET /inquiry/lcd_products/{model}
 */
export async function fetchLCDProductDetail(
  model: string,
): Promise<ProductApiResponse<LCDProduct>> {
  const res = await client.get<ProductApiResponse<LCDProduct>>(
    `/inquiry/lcd_products/${encodeURIComponent(model)}`,
  );
  return res.data;
}

