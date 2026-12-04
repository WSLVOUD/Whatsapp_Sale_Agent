import { create } from 'zustand';
import type { DSProduct, DSFilterOptions } from '../types';
import { fetchDSProducts, fetchDSFilterOptions, fetchDSProductDetail } from '../api';

interface DSState {
  products: DSProduct[];
  filterOptions: DSFilterOptions | null;
  pagination: Record<string, unknown> | null;
  selectedType: string | undefined;
  loading: boolean;
  detailProduct: DSProduct | null;
  detailLoading: boolean;
  detailOpen: boolean;

  fetchProducts: (page?: number) => Promise<void>;
  fetchFilterOptions: () => Promise<void>;
  setFilter: (type: string | undefined) => void;
  setPage: (page: number) => void;
  openDetail: (type: string) => Promise<void>;
  closeDetail: () => void;
}

export const useDSStore = create<DSState>((set, get) => ({
  products: [], filterOptions: null, pagination: null,
  selectedType: undefined, loading: false,
  detailProduct: null, detailLoading: false, detailOpen: false,

  fetchProducts: async (page?: number) => {
    const p = page ?? (get().pagination as Record<string, number>)?.page ?? 1;
    set({ loading: true });
    try {
      const res = await fetchDSProducts(get().selectedType, p, 12);
      if (res.code === 200) {
        set({ products: res.data.list as unknown as DSProduct[], pagination: res.data.pagination });
      }
    } catch { set({ products: [], pagination: null }); }
    finally { set({ loading: false }); }
  },

  fetchFilterOptions: async () => {
    try { const res = await fetchDSFilterOptions(); if (res.code === 200) set({ filterOptions: res.data }); }
    catch { /* 静默 */ }
  },

  setFilter: (type) => { set({ selectedType: type }); get().fetchProducts(1); },
  setPage: (page) => get().fetchProducts(page),

  openDetail: async (type: string) => {
    set({ detailOpen: true, detailLoading: true, detailProduct: null });
    try {
      const res = await fetchDSProductDetail(type);
      if (res.code === 200) set({ detailProduct: res.data });
    } catch { set({ detailProduct: null }); }
    finally { set({ detailLoading: false }); }
  },

  closeDetail: () => set({ detailOpen: false, detailProduct: null }),
}));
