import { create } from 'zustand';
import type { LPProduct, LPFilterOptions } from '../types';
import { fetchLPProducts, fetchLPFilterOptions, fetchLPProductDetail } from '../api';

interface LPState {
  products: LPProduct[];
  filterOptions: LPFilterOptions | null;
  pagination: Record<string, unknown> | null;
  selectedType: string | undefined;
  loading: boolean;
  detailProduct: LPProduct | null;
  detailLoading: boolean;
  detailOpen: boolean;

  fetchProducts: (page?: number) => Promise<void>;
  fetchFilterOptions: () => Promise<void>;
  setFilter: (type: string | undefined) => void;
  setPage: (page: number) => void;
  openDetail: (type: string, item: string) => Promise<void>;
  closeDetail: () => void;
}

export const useLPStore = create<LPState>((set, get) => ({
  products: [], filterOptions: null, pagination: null,
  selectedType: undefined, loading: false,
  detailProduct: null, detailLoading: false, detailOpen: false,

  fetchProducts: async (page?: number) => {
    const p = page ?? (get().pagination as Record<string, number>)?.page ?? 1;
    set({ loading: true });
    try {
      const res = await fetchLPProducts(get().selectedType, p, 12);
      if (res.code === 200) { set({ products: res.data.list, pagination: res.data.pagination }); }
    } catch { set({ products: [], pagination: null }); }
    finally { set({ loading: false }); }
  },

  fetchFilterOptions: async () => {
    try { const res = await fetchLPFilterOptions(); if (res.code === 200) set({ filterOptions: res.data }); }
    catch { /* 静默 */ }
  },

  setFilter: (type) => { set({ selectedType: type }); get().fetchProducts(1); },
  setPage: (page) => get().fetchProducts(page),

  openDetail: async (type: string, item: string) => {
    set({ detailOpen: true, detailLoading: true, detailProduct: null });
    try { const res = await fetchLPProductDetail(type, item); if (res.code === 200) set({ detailProduct: res.data }); }
    catch { set({ detailProduct: null }); }
    finally { set({ detailLoading: false }); }
  },

  closeDetail: () => set({ detailOpen: false, detailProduct: null }),
}));
