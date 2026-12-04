import { create } from 'zustand';
import type { LEDProduct, LCDProduct, ControllerProduct } from '../types';

// ---- 类型 ----
export interface CartLEDItem {
  key: string;
  product: LEDProduct;
  length: number; height: number;
  cbLength: number; cbHeight: number;
  cbLengthCount: number; cbHeightCount: number;
  cabinetCount: number;
  realLength: number; realHeight: number; realArea: number;
  totalPrice: number;
}

export interface CartLCDItem {
  key: string;
  product: LCDProduct;
  item: string;
  model: string;
  fobPrice: number;
  qty: number;
  description: string;
}

export interface CartCtrlItem {
  key: string;
  product: ControllerProduct;
  item: string;
  model: string;
  fobPrice: number;
  qty: number;
  description: string;
  ctrlType: string;
}

export interface CartDSItem {
  key: string;
  productType: string;
  specKey: string;
  model: string;
  selectedPriceKey: string;
  priceLabel: string;
  unitPrice: number;
  qty: number;
  remark: string;
}

export interface CartLPItem {
  key: string;
  item: string;
  productType: string;
  specKey: string;
  model: string;
  unitPrice: number;
  qty: number;
  description: string;
}

// ---- Store ----
interface CartState {
  ledItems: CartLEDItem[];
  lcdItems: CartLCDItem[];
  ctrlItems: CartCtrlItem[];
  dsItems: CartDSItem[];
  lpItems: CartLPItem[];

  addLEDItem: (item: CartLEDItem) => void;
  removeLEDItem: (key: string) => void;

  addLCDItem: (item: CartLCDItem) => void;
  removeLCDItem: (key: string) => void;

  addCtrlItem: (item: CartCtrlItem) => void;
  removeCtrlItem: (key: string) => void;

  addDSItem: (item: CartDSItem) => void;
  removeDSItem: (key: string) => void;

  addLPItem: (item: CartLPItem) => void;
  removeLPItem: (key: string) => void;

  clearAllCarts: () => void;
  totalLEDAmount: () => number;
  totalLCDAmount: () => number;
  totalCtrlAmount: () => number;
  totalDSAmount: () => number;
  totalLPAmount: () => number;
  grandTotal: () => number;
  totalItemCount: () => number;
}

let _keyCounter = 0;
const nextKey = () => `cart_${Date.now()}_${++_keyCounter}`;

export const useCartStore = create<CartState>((set, get) => ({
  ledItems: [],
  lcdItems: [],
  ctrlItems: [],
  dsItems: [],
  lpItems: [],

  addLEDItem: (item) => set((s) => ({ ledItems: [...s.ledItems, { ...item, key: item.key || nextKey() }] })),
  removeLEDItem: (key) => set((s) => ({ ledItems: s.ledItems.filter((i) => i.key !== key) })),

  addLCDItem: (item) => set((s) => ({ lcdItems: [...s.lcdItems, { ...item, key: item.key || nextKey() }] })),
  removeLCDItem: (key) => set((s) => ({ lcdItems: s.lcdItems.filter((i) => i.key !== key) })),

  addCtrlItem: (item) => set((s) => ({ ctrlItems: [...s.ctrlItems, { ...item, key: item.key || nextKey() }] })),
  removeCtrlItem: (key) => set((s) => ({ ctrlItems: s.ctrlItems.filter((i) => i.key !== key) })),

  addDSItem: (item) => set((s) => ({ dsItems: [...s.dsItems, { ...item, key: item.key || nextKey() }] })),
  removeDSItem: (key) => set((s) => ({ dsItems: s.dsItems.filter((i) => i.key !== key) })),

  addLPItem: (item) => set((s) => ({ lpItems: [...s.lpItems, { ...item, key: item.key || nextKey() }] })),
  removeLPItem: (key) => set((s) => ({ lpItems: s.lpItems.filter((i) => i.key !== key) })),

  clearAllCarts: () => set({ ledItems: [], lcdItems: [], ctrlItems: [], dsItems: [], lpItems: [] }),

  totalLEDAmount: () => get().ledItems.reduce((s, i) => s + i.totalPrice, 0),
  totalLCDAmount: () => get().lcdItems.reduce((s, i) => s + i.fobPrice * i.qty, 0),
  totalCtrlAmount: () => get().ctrlItems.reduce((s, i) => s + i.fobPrice * i.qty, 0),
  totalDSAmount: () => get().dsItems.reduce((s, i) => s + i.unitPrice * i.qty, 0),
  totalLPAmount: () => get().lpItems.reduce((s, i) => s + i.unitPrice * i.qty, 0),
  grandTotal: () => get().totalLEDAmount() + get().totalLCDAmount() + get().totalCtrlAmount() + get().totalDSAmount() + get().totalLPAmount(),
  totalItemCount: () => get().ledItems.length + get().lcdItems.length + get().ctrlItems.length + get().dsItems.length + get().lpItems.length,
}));
