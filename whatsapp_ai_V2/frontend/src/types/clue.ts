/** 线索实体 —— 对应后端 ClueListItem */
export interface Clue {
  id: number;
  customer_name: string;
  create_time: string;
  owner: string;
  source: string;
  lead_level: string;
  follow_up_status: string;
  company_name: string;
  country_region: string;
  product_category: string;
  expected_return_public_date: string;
  remark: string;
  email: string;
  whatsapp: string;
}

/** 线索列表查询参数 */
export interface ClueQuery {
  page: number;
  page_size: number;
  owner?: string;
}

/** 创建线索表单数据 */
export interface ClueFormData {
  customer_name: string;
  owner: string;
  source: string;
  follow_up_status: string;
  product_category: string;
  lead_level: string;
  company_name: string;
  country_region: string;
  email: string;
  whatsapp: string;
  remark: string;
}

/** 可更新的线索字段（全部可选，id/create_time/expected_return_public_date 不可编辑） */
export interface ClueUpdateData {
  customer_name?: string;
  owner?: string;
  source?: string;
  follow_up_status?: string;
  product_category?: string;
  lead_level?: string;
  company_name?: string;
  country_region?: string;
  remark?: string;
  email?: string;
  whatsapp?: string;
}
