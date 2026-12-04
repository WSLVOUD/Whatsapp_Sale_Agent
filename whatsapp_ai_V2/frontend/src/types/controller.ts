/** 控制器产品实体（对应 controllers.json 字段） */
export interface ControllerProduct {
  type: string;
  Item: string;
  Model: string;
  FOB_Price: number;
  Description: string;
}

/** 控制器产品查询参数 */
export interface ControllerProductQuery {
  type?: string;
  page: number;
  page_size: number;
}

/** 筛选选项 */
export interface ControllerFilterOptions {
  types: string[];
}
