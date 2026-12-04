/** 单个规格 */
export interface DSSpec {
  Model: string;
  Unit_Price: number;
  "Unit_Price+Infrared__Touch": number | string;
  "Unit_Price+Capacitive__Touch": number | string;
  Remark: string;
}

/** 数字标牌产品实体 */
export interface DSProduct {
  Type: string;
  Picture: string | null;
  Specs: Record<string, DSSpec>;
}

/** 筛选选项 */
export interface DSFilterOptions {
  types: string[];
}
