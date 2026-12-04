import client from './client';
import type {
  ProductApiResponse,
  LEDOutputData,
  QuotationCreateRequest,
  QuotationCreateResult,
} from '../types';

/**
 * LED 显示屏计算
 * POST /inquiry/led_calculate
 */
export async function calculateLED(data: {
  model: string;
  length: number;
  height: number;
}): Promise<ProductApiResponse<LEDOutputData>> {
  const res = await client.post<ProductApiResponse<LEDOutputData>>(
    '/inquiry/led_calculate',
    data,
  );
  return res.data;
}

/**
 * 创建报价单
 * POST /inquiry/quotation/create
 */
export async function createQuotation(
  data: QuotationCreateRequest,
): Promise<ProductApiResponse<QuotationCreateResult>> {
  const res = await client.post<ProductApiResponse<QuotationCreateResult>>(
    '/inquiry/quotation/create',
    data,
  );
  return res.data;
}

/**
 * 下载报价单 Excel
 * 通过 axios 带 token 请求，然后触发浏览器下载
 */
export async function downloadQuotationExcel(filename: string): Promise<void> {
  const res = await client.get(
    `/inquiry/quotation/download/${encodeURIComponent(filename)}`,
    { responseType: 'blob' },
  );

  // 从响应头或文件名推断
  const url = window.URL.createObjectURL(new Blob([res.data]));
  const link = document.createElement('a');
  link.href = url;
  link.setAttribute('download', filename);
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(url);
}
