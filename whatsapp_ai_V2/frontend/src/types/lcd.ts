/** LCD 产品实体（对应 lcds.json 中的字段） */
export interface LCDProduct {
  type: string;
  category: string;
  Model: string;
  /** 产品名称（非必有，优先显示） */
  Item?: string;
  /** 产品图片绝对路径（非必有） */
  Picture?: string;
  /** 尺寸（screen / bracket 类才有） */
  Size?: string;
  /** 价格（必有） */
  FOB_Price: number;
  /** 升级版价格（少部分产品才有） */
  "FOB_Price(IFP+Cam+Mic)"?: number;
  /** 长文字说明（非必有，含换行符） */
  Description?: string;
  /** 其他动态字段 */
  [key: string]: unknown;
}

/** LCD 产品列表查询参数 */
export interface LCDProductQuery {
  category?: string;
  type?: string;
  page: number;
  page_size: number;
}

/** LCD 筛选选项 */
export interface LCDFilterOptions {
  categories: string[];
  types_by_category: Record<string, string[]>;
}

/** LCD 产品列表响应 data 字段 */
export interface LCDProductListData {
  list: LCDProduct[];
  pagination: {
    page: number;
    page_size: number;
    total: number;
    total_pages: number;
    has_next: boolean;
    has_prev: boolean;
  };
  filters: {
    category: string | null;
    type: string | null;
  };
}
