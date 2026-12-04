/** 公海客户实体 —— 对应后端 PublicCustomerListItem */
export interface PublicCustomer {
  id: number;
  phone_number: string;
  pushname: string | null;
  company: string | null;
  email: string | null;
  remarks: string | null;
  business_count: number;
  recipient: string | null;        // 前负责人
  return_reason: string | null;    // 退回原因
  return_time: string | null;      // 退回时间
  return_counts: number | null;    // 退回次数
}

/** 公海客户列表查询参数 */
export interface PublicCustomerQuery {
  page: number;
  page_size: number;
  search?: string;
  recipient?: string;
}

/** 可更新的公海客户字段（全部可选） */
export interface PublicCustomerUpdateData {
  pushname?: string;
  company?: string;
  email?: string;
  remarks?: string;
  return_reason?: string;
}
