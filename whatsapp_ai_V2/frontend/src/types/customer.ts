/** 客户实体 —— 对应后端 CustomerListItem */
export interface Customer {
  id: number;
  phone_number: string;
  recipient: string | null;
  pushname: string | null;
  country: string | null;
  company: string | null;
  source: string | null;
  product: string | null;
  email: string | null;
  state_follow: number;
  follow_lable: string | null;
  star_rating: string | null;
  remarks: string | null;
  user_info: string | null;
  project_info: string | null;
  business_count: number;
  customer_time: string | null;
  sales_time: string | null;
}

/** 客户列表查询参数 */
export interface CustomerQuery {
  page: number;
  page_size: number;
  state_follow?: number;
  recipient?: string;
  search?: string;
}

/** 可更新的客户字段（全部可选） */
export interface CustomerUpdateData {
  pushname?: string;
  recipient?: string;
  country?: string;
  company?: string;
  source?: string;
  product?: string;
  email?: string;
  follow_lable?: string;
  star_rating?: string;
  remarks?: string;
  user_info?: string;
  project_info?: string;
}
