/** LED 产品实体 */
export interface LEDProduct {
  id: number;
  model: string;
  performance: string;
  pixel_pitch: string;
  in_out: string;
  type: string;
  cabinets_size: string;
  usd_sqm_ex: number;
  usd_sqm_ch: number;
  args: Record<string, unknown>;
}

/** LED 产品列表查询参数 */
export interface LEDProductQuery {
  performance?: string;
  in_out?: string;
  type?: string;
  page: number;
  page_size: number;
}

/** 分页信息 */
export interface LEDPagination {
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
  has_next: boolean;
  has_prev: boolean;
}

/** 筛选选项 */
export interface LEDFilterOptions {
  performances: string[];
  in_outs: string[];
  types: string[];
}

/** LED 产品列表响应 data 字段 */
export interface LEDProductListData {
  list: LEDProduct[];
  pagination: LEDPagination;
  filters: {
    performance: string | null;
    in_out: string | null;
    type: string | null;
  };
}

/** API 通用响应包裹（产品模块用 code/message 格式） */
export interface ProductApiResponse<T> {
  code: number;
  message: string;
  data: T;
}

// ==================== 报价相关类型 ====================

/** LED 计算输出（用于报价请求） */
export interface LEDOutputData {
  model: string;
  qty: number;
  square_price: number;
  subtotal: number;
  args: Record<string, unknown>;
}

/** LCD 产品输出（用于报价请求） */
export interface LCDOutputData {
  model: string;
  qty: number;
  unit_price: number;
  subtotal: number;
  spec?: string;
  lcd_type?: string;
}

/** 客户信息（报价用） */
export interface QuotationCustomerInfo {
  name: string;
  phone: string;
  email: string;
  company?: string;
}

/** 销售员信息（报价用） */
export interface QuotationSalesInfo {
  name: string;
  phone: string;
  email: string;
}

/** 创建报价单请求体 */
export interface QuotationCreateRequest {
  customer_info: QuotationCustomerInfo;
  sales_info: QuotationSalesInfo;
  leds: LEDOutputData[];
  lcds?: LCDOutputData[];
  controllers?: { model: string; qty: number; unit_price: number; subtotal: number; spec?: string; ctrl_type?: string }[];
}

/** 创建报价单返回结果 */
export interface QuotationCreateResult {
  excel_filename: string;
}
