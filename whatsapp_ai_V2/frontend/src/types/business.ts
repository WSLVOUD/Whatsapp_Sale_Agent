/** 商机实体 —— 对应后端 BusinessListItem */
export interface Business {
  id: number;
  order_name: string;
  company: string | null;
  pushname: string;
  type_label: string | null;
  create_at: string;
  recipient: string;
  state: string | null;
  stage: string | null;
  win_rate: number | null;
  expected_amount: number | null;
  deal_amount: number | null;
  remarks: string | null;
}

/** 商机列表查询参数 */
export interface BusinessQuery {
  page: number;
  page_size: number;
  recipient?: string;
  state?: string;
  search?: string;
}

/** 新增商机表单数据 */
export interface BusinessFormData {
  order_name: string;
  company?: string;
  pushname: string;
  type_label?: string;
  recipient: string;
  state?: string;
  stage?: string;
  win_rate?: number;
  expected_amount?: number;
  deal_amount?: number;
  remarks?: string;
}

/** 可更新的商机字段（全部可选） */
export interface BusinessUpdateData {
  order_name?: string;
  company?: string;
  pushname?: string;
  type_label?: string;
  recipient?: string;
  state?: string;
  stage?: string;
  win_rate?: number;
  expected_amount?: number;
  deal_amount?: number;
  remarks?: string;
}

