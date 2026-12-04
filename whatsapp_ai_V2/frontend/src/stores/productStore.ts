import { create } from 'zustand';
import type { LEDProduct, LEDFilterOptions, LEDPagination } from '../types';
import { fetchLEDProducts, fetchLEDFilterOptions, fetchLEDProductDetail } from '../api';

interface ProductState {
  // ---- 数据 ----
  products: LEDProduct[];
  filterOptions: LEDFilterOptions | null;
  pagination: LEDPagination | null;
  /** 当前选中的筛选条件 */
  selectedPerformance: string | undefined;
  selectedInOut: string | undefined;
  selectedType: string | undefined;
  loading: boolean;
  /** 详情弹窗 */
  detailProduct: LEDProduct | null;
  detailLoading: boolean;
  detailOpen: boolean;

  // ---- 操作 ----
  fetchProducts: (page?: number) => Promise<void>;
  fetchFilterOptions: () => Promise<void>;
  setFilter: (key: 'performance' | 'in_out' | 'type', value: string | undefined) => void;
  setPage: (page: number) => void;
  openDetail: (model: string) => Promise<void>;
  closeDetail: () => void;
}

export const useProductStore = create<ProductState>((set, get) => ({
  products: [],
  filterOptions: null,
  pagination: null,
  selectedPerformance: undefined,
  selectedInOut: undefined,
  selectedType: undefined,
  loading: false,
  detailProduct: null,
  detailLoading: false,
  detailOpen: false,

  fetchProducts: async (page?: number) => {
    const p = page ?? get().pagination?.page ?? 1;
    const { selectedPerformance, selectedInOut, selectedType } = get();

    set({ loading: true });

    try {
      const res = await fetchLEDProducts({
        performance: selectedPerformance || undefined,
        in_out: selectedInOut || undefined,
        type: selectedType || undefined,
        page: p,
        page_size: 12,
      });
      if (res.code === 200) {
        set({
          products: res.data.list,
          pagination: res.data.pagination,
        });
      }
    } catch {
      set({ products: [], pagination: null });
    } finally {
      set({ loading: false });
    }
  },

  fetchFilterOptions: async () => {
    try {
      const res = await fetchLEDFilterOptions();
      if (res.code === 200) {
        set({ filterOptions: res.data });
      }
    } catch {
      // 静默失败，筛选下拉为空
    }
  },

  setFilter: (key, value) => {
    const updates: Partial<ProductState> = {};
    if (key === 'performance') updates.selectedPerformance = value;
    if (key === 'in_out') updates.selectedInOut = value;
    if (key === 'type') updates.selectedType = value;
    set(updates);
    // 筛选条件变化后回到第一页
    get().fetchProducts(1);
  },

  setPage: (page: number) => {
    get().fetchProducts(page);
  },

  openDetail: async (model: string) => {
    set({ detailOpen: true, detailLoading: true, detailProduct: null });
    try {
      const res = await fetchLEDProductDetail(model);
      if (res.code === 200) {
        set({ detailProduct: res.data });
      }
    } catch {
      set({ detailProduct: null });
    } finally {
      set({ detailLoading: false });
    }
  },

  closeDetail: () => {
    set({ detailOpen: false, detailProduct: null });
  },
}));
