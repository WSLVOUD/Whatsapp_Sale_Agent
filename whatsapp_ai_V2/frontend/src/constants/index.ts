import type { ModuleConfig } from '../types';

/** 每页显示条数 */
export const PAGE_SIZE = 100;

/** 必填字段列表 */
export const REQUIRED_FIELDS: string[] = [
  'customer_name',
  'owner',
  'source',
  'follow_up_status',
  'product_category',
  'lead_level',
  'company_name',
  'country_region',
  'remark',
  'email',
  'whatsapp',
];

/** 线索来源选项 */
export const SOURCE_OPTIONS = ['官网', '展会', '转介绍', '主动开发', '其他'] as const;

/** 跟进状态选项 */
export const FOLLOW_UP_STATUS_OPTIONS = ['待跟进', '待激活', '逼单中', '已成交', '无效客户', '重点客户'] as const;

/** 线索等级选项 */
export const LEAD_LEVEL_OPTIONS = ['A', 'B', 'C', 'D'] as const;

/** 模块配置表 */
export const MODULE_CONFIG: Record<string, ModuleConfig> = {
  clue: {
    key: 'clue',
    title: '线索管理',
    icon: '🔍',
    hasCreate: true,
  },
  customer: {
    key: 'customer',
    title: '客户管理',
    icon: '👤',
    hasCreate: false,
  },
  public: {
    key: 'public',
    title: '公海客户',
    icon: '🌊',
    hasCreate: false,
  },
  opportunity: {
    key: 'opportunity',
    title: '商机信息',
    icon: '💼',
    hasCreate: false,
  },
  order: {
    key: 'order',
    title: '订单管理',
    icon: '📋',
    hasCreate: false,
  },
  products: {
    key: 'products',
    title: '产品管理',
    icon: '📦',
    hasCreate: false,
  },
  cart: {
    key: 'cart',
    title: '购物车',
    icon: '🛒',
    hasCreate: false,
  },
  email: {
    key: 'email',
    title: '邮箱',
    icon: '📧',
    hasCreate: false,
  },
};

/** 线索表格列名映射（后端字段 → 中文表头） */
export const CLUE_COLUMNS: { key: keyof import('../types').Clue; title: string }[] = [
  { key: 'customer_name', title: '客户姓名' },
  { key: 'create_time', title: '创建时间' },
  { key: 'owner', title: '负责人' },
  { key: 'source', title: '线索来源' },
  { key: 'lead_level', title: '线索等级' },
  { key: 'follow_up_status', title: '跟进状态' },
  { key: 'company_name', title: '公司名称' },
  { key: 'country_region', title: '国家地区' },
  { key: 'product_category', title: '需求产品大类' },
  { key: 'expected_return_public_date', title: '预计退公海日期' },
  { key: 'remark', title: '需求备注' },
  { key: 'email', title: '邮箱' },
  { key: 'whatsapp', title: 'Whatsapp' },
];

/** 跟进状态映射 */
export const STATE_FOLLOW_MAP: Record<number, string> = {
  0: '待跟进',
  1: '待激活',
  2: '逼单中',
  3: '已成交',
  5: '无效客户',
  6: '重点客户'
};

/** 客户表格列名映射（合成 key 在 CustomerTable 中特殊处理） */
export const CUSTOMER_COLUMNS: {
  key: keyof import('../types').Customer | 'whatsapp_display' | 'latest_time';
  title: string;
}[] = [
  { key: 'business_count', title: '商机数量' },
  { key: 'pushname', title: '客户姓名' },
  { key: 'whatsapp_display', title: 'WhatsApp' },
  { key: 'country', title: '国家' },
  { key: 'company', title: '公司名称' },
  { key: 'email', title: '客户邮箱' },
  { key: 'source', title: '询盘来源' },
  { key: 'product', title: '产品类型' },
  { key: 'latest_time', title: '最近跟进时间' },
  { key: 'recipient', title: '负责人' },
  { key: 'project_info', title: '项目信息' },
  { key: 'user_info', title: '客户信息' },
  { key: 'follow_lable', title: '跟进状态' },
  { key: 'star_rating', title: '客户星级' },
  { key: 'remarks', title: '备注' },
];

/** 商机类型选项 */
export const TYPE_LABEL_OPTIONS = ['询盘商机', '技术支持订单'] as const;

/** 商机状态选项 */
export const STATE_OPTIONS = ['进行中', '赢单', '输单'] as const;

/** 销售阶段选项 */
export const STAGE_OPTIONS = ['需求确认', '发送报价', '客户反馈', '成交', '输单'] as const;

/** 销售阶段 → { 状态, 赢率 } 自动推导 */
export const STAGE_DERIVE_MAP: Record<string, { state: string; win_rate: number }> = {
  '需求确认': { state: '进行中', win_rate: 0 },
  '发送报价': { state: '进行中', win_rate: 50 },
  '客户反馈': { state: '进行中', win_rate: 80 },
  '成交':     { state: '赢单',   win_rate: 100 },
  '输单':     { state: '输单',   win_rate: 0 },
};

/** 公海客户表格列名映射 */
export const PUBLIC_CUSTOMER_COLUMNS: {
  key: keyof import('../types').PublicCustomer | 'whatsapp_display';
  title: string;
}[] = [
  { key: 'pushname', title: '客户名称' },
  { key: 'company', title: '公司名称' },
  { key: 'email', title: '客户邮箱' },
  { key: 'whatsapp_display', title: 'WhatsApp' },
  { key: 'remarks', title: '备注' },
  { key: 'business_count', title: '商机数量' },
  { key: 'recipient', title: '前负责人' },
  { key: 'return_reason', title: '退回原因' },
  { key: 'return_time', title: '退回时间' },
  { key: 'return_counts', title: '退回次数' },
];

/** 商机表格列名映射 */
export const BUSINESS_COLUMNS: {
  key: keyof import('../types').Business | 'expected_amount_display' | 'deal_amount_display';
  title: string;
}[] = [
  { key: 'order_name', title: '商机名称' },
  { key: 'company', title: '公司名称' },
  { key: 'pushname', title: '客户名称' },
  { key: 'type_label', title: '商机类型' },
  { key: 'create_at', title: '创建时间' },
  { key: 'recipient', title: '负责人姓名' },
  { key: 'state', title: '状态' },
  { key: 'stage', title: '销售阶段' },
  { key: 'win_rate', title: '赢率' },
  { key: 'expected_amount_display', title: '预计销售金额' },
  { key: 'deal_amount_display', title: '成交金额' },
  { key: 'remarks', title: '商机备注' },
];
