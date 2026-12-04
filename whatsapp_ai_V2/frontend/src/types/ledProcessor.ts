export interface LPSpec {
  Model: string;
  Max_pixel: string;
  Price_FOB: number;
  Description: string;
}

export interface LPProduct {
  Type: string;
  Item: string;
  Specs: Record<string, LPSpec>;
}

export interface LPFilterOptions {
  types: string[];
}
