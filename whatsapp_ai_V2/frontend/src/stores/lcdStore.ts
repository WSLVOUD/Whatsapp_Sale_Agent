import { create } from 'zustand';
import type { LCDProduct, LCDFilterOptions } from '../types';
import { fetchLCDProducts, fetchLCDFilterOptions, fetchLCDProductDetail } from '../api';
import type { LCDProductListData } from '../types/lcd';

interface LCDState {
  products: LCDProduct[];
  filterOptions: LCDFilterOptions | null;
  pagination: LCDProductListData['pagination'] | null;
  selectedCategory: string | undefined;
  selectedType: string | undefined;
  loading: boolean;
  detailProduct: LCDProduct | null;
  detailLoading: boolean;
  detailOpen: boolean;

  fetchProducts: (page?: number) => Promise<void>;
  fetchFilterOptions: () => Promise<void>;
  setFilter: (key: 'category' | 'type', value: string | undefined) => void;
  setPage: (page: number) => void;
  openDetail: (model: string) => Promise<void>;
  closeDetail: () => void;
}

export const useLCDStore = create<LCDState>((set, get) => ({
  products: [],
  filterOptions: null,
  pagination: null,
  selectedCategory: undefined,
  selectedType: undefined,
  loading: false,
  detailProduct: null,
  detailLoading: false,
  detailOpen: false,

  fetchProducts: async (page?: number) => {
    const p = page ?? get().pagination?.page ?? 1;
    const { selectedCategory, selectedType } = get();
    set({ loading: true });
    try {
      const res = await fetchLCDProducts({
        category: selectedCategory || undefined,
        type: selectedType || undefined,
        page: p,
        page_size: 12,
      });
      if (res.code === 200) {
        set({ products: res.data.list, pagination: res.data.pagination });
      }
    } catch {
      set({ products: [], pagination: null });
    } finally {
      set({ loading: false });
    }
  },

  fetchFilterOptions: async () => {
    try {
      const res = await fetchLCDFilterOptions();
      if (res.code === 200) set({ filterOptions: res.data });
    } catch { /* 静默 */ }
  },

  setFilter: (key, value) => {
    if (key === 'category') set({ selectedCategory: value, selectedType: undefined });
    if (key === 'type') set({ selectedType: value });
    get().fetchProducts(1);
  },

  setPage: (page: number) => get().fetchProducts(page),

  openDetail: async (model: string) => {
    set({ detailOpen: true, detailLoading: true, detailProduct: null });
    try {
      const res = await fetchLCDProductDetail(model);
      if (res.code === 200) set({ detailProduct: res.data });
    } catch {
      set({ detailProduct: null });
    } finally {
      set({ detailLoading: false });
    }
  },

  closeDetail: () => set({ detailOpen: false, detailProduct: null }),
}));
