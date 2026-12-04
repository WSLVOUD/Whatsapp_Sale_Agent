import client from './client';
import type {
  LEDProductQuery,
  LEDProductListData,
  LEDFilterOptions,
  LEDProduct,
  ProductApiResponse,
} from '../types';

/**
 * 获取 LED 产品列表（分页 + 筛选）
 * POST /inquiry/led_products
 */
export async function fetchLEDProducts(
  query: LEDProductQuery,
): Promise<ProductApiResponse<LEDProductListData>> {
  const res = await client.post<ProductApiResponse<LEDProductListData>>(
    '/inquiry/led_products',
    query,
  );
  return res.data;
}

/**
 * 获取 LED 产品筛选选项
 * GET /inquiry/led_products/filters
 */
export async function fetchLEDFilterOptions(): Promise<
  ProductApiResponse<LEDFilterOptions>
> {
  const res = await client.get<ProductApiResponse<LEDFilterOptions>>(
    '/inquiry/led_products/filters',
  );
  return res.data;
}

/**
 * 获取单个 LED 产品详情
 * GET /inquiry/led_products/{model}
 */
export async function fetchLEDProductDetail(
  model: string,
): Promise<ProductApiResponse<LEDProduct>> {
  const res = await client.get<ProductApiResponse<LEDProduct>>(
    `/inquiry/led_products/${encodeURIComponent(model)}`,
  );
  return res.data;
}
