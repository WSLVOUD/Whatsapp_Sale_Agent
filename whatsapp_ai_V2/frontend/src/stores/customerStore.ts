import { create } from 'zustand';
import type { Customer, CustomerUpdateData } from '../types';
import { fetchCustomerList, updateCustomer } from '../api';
import { PAGE_SIZE } from '../constants';

interface CustomerState {
  // ---- 数据 ----
  customers: Customer[];
  totalCount: number;
  currentPage: number;
  totalPages: number;
  filterRecipient: string;
  filterStateFollow: number | undefined;
  filterSearch: string;
  loading: boolean;

  // ---- 操作 ----
  fetchCustomers: (page?: number) => Promise<void>;
  setRecipientFilter: (recipient: string) => void;
  setStateFollowFilter: (state: number | undefined) => void;
  setSearchFilter: (search: string) => void;
  setPage: (page: number) => void;
  resetFilters: () => void;
  updateCustomerInfo: (id: number, data: CustomerUpdateData) => Promise<{ status: string; message: string; updated: boolean }>;
}

export const useCustomerStore = create<CustomerState>((set, get) => ({
  customers: [],
  totalCount: 0,
  currentPage: 1,
  totalPages: 1,
  filterRecipient: '',
  filterStateFollow: undefined,
  filterSearch: '',
  loading: false,

  fetchCustomers: async (page?: number) => {
    const p = page ?? get().currentPage;
    set({ loading: true, currentPage: p });

    try {
      const { filterRecipient, filterStateFollow, filterSearch } = get();
      const res = await fetchCustomerList({
        page: p,
        page_size: PAGE_SIZE,
        recipient: filterRecipient || undefined,
        state_follow: filterStateFollow,
        search: filterSearch || undefined,
      });
      set({
        customers: res.data ?? [],
        totalCount: res.total_count ?? 0,
        totalPages: res.total_pages ?? 1,
        currentPage: res.page ?? p,
      });
    } catch {
      set({ customers: [] });
    } finally {
      set({ loading: false });
    }
  },

  setRecipientFilter: (recipient: string) => {
    set({ filterRecipient: recipient, currentPage: 1 });
    get().fetchCustomers(1);
  },

  setStateFollowFilter: (state: number | undefined) => {
    set({ filterStateFollow: state, currentPage: 1 });
    get().fetchCustomers(1);
  },

  setSearchFilter: (search: string) => {
    set({ filterSearch: search, currentPage: 1 });
    get().fetchCustomers(1);
  },

  setPage: (page: number) => {
    get().fetchCustomers(page);
  },

  resetFilters: () => {
    set({
      filterRecipient: '',
      filterStateFollow: undefined,
      filterSearch: '',
      currentPage: 1,
    });
    get().fetchCustomers(1);
  },

  updateCustomerInfo: async (id: number, data: CustomerUpdateData) => {
    const result = await updateCustomer(id, data);
    if (result.updated) {
      // 刷新当前页
      await get().fetchCustomers();
    }
    return result;
  },
}));
