import { create } from 'zustand';
import type { PublicCustomer, PublicCustomerUpdateData } from '../types';
import { fetchPublicCustomerList, updatePublicCustomer } from '../api';
import { PAGE_SIZE } from '../constants';

interface PublicCustomerState {
  // ---- 数据 ----
  customers: PublicCustomer[];
  totalCount: number;
  currentPage: number;
  totalPages: number;
  filterRecipient: string;
  filterSearch: string;
  loading: boolean;

  // ---- 操作 ----
  fetchCustomers: (page?: number) => Promise<void>;
  setRecipientFilter: (recipient: string) => void;
  setSearchFilter: (search: string) => void;
  setPage: (page: number) => void;
  resetFilters: () => void;
  updateCustomerInfo: (id: number, data: PublicCustomerUpdateData) => Promise<{ status: string; message: string; updated: boolean }>;
}

export const usePublicCustomerStore = create<PublicCustomerState>((set, get) => ({
  customers: [],
  totalCount: 0,
  currentPage: 1,
  totalPages: 1,
  filterRecipient: '',
  filterSearch: '',
  loading: false,

  fetchCustomers: async (page?: number) => {
    const p = page ?? get().currentPage;
    set({ loading: true, currentPage: p });

    try {
      const { filterRecipient, filterSearch } = get();
      const res = await fetchPublicCustomerList({
        page: p,
        page_size: PAGE_SIZE,
        recipient: filterRecipient || undefined,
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
      filterSearch: '',
      currentPage: 1,
    });
    get().fetchCustomers(1);
  },

  updateCustomerInfo: async (id: number, data: PublicCustomerUpdateData) => {
    const result = await updatePublicCustomer(id, data);
    if (result.updated) {
      await get().fetchCustomers();
    }
    return result;
  },
}));
