import { create } from 'zustand';
import type { Business, BusinessFormData, BusinessUpdateData } from '../types';
import { fetchBusinessList, createBusiness, updateBusiness, deleteBusiness } from '../api';
import { PAGE_SIZE } from '../constants';

interface BusinessState {
  businesses: Business[];
  totalCount: number;
  currentPage: number;
  totalPages: number;
  filterRecipient: string;
  filterState: string;
  filterSearch: string;
  loading: boolean;
  submitting: boolean;

  fetchList: (page?: number) => Promise<void>;
  setRecipientFilter: (recipient: string) => void;
  setStateFilter: (state: string) => void;
  setSearchFilter: (search: string) => void;
  setPage: (page: number) => void;
  resetFilters: () => void;
  submitCreate: (data: BusinessFormData) => Promise<boolean>;
  updateInfo: (id: number, data: BusinessUpdateData) => Promise<{ status: string; message: string; updated: boolean }>;
  remove: (id: number) => Promise<boolean>;
}

export const useBusinessStore = create<BusinessState>((set, get) => ({
  businesses: [],
  totalCount: 0,
  currentPage: 1,
  totalPages: 1,
  filterRecipient: '',
  filterState: '',
  filterSearch: '',
  loading: false,
  submitting: false,

  fetchList: async (page?: number) => {
    const p = page ?? get().currentPage;
    set({ loading: true, currentPage: p });
    try {
      const { filterRecipient, filterState, filterSearch } = get();
      const res = await fetchBusinessList({
        page: p,
        page_size: PAGE_SIZE,
        recipient: filterRecipient || undefined,
        state: filterState || undefined,
        search: filterSearch || undefined,
      });
      set({
        businesses: res.data ?? [],
        totalCount: res.total_count ?? 0,
        totalPages: res.total_pages ?? 1,
        currentPage: res.page ?? p,
      });
    } catch {
      set({ businesses: [] });
    } finally {
      set({ loading: false });
    }
  },

  setRecipientFilter: (recipient: string) => { set({ filterRecipient: recipient, currentPage: 1 }); get().fetchList(1); },
  setStateFilter: (state: string) => { set({ filterState: state, currentPage: 1 }); get().fetchList(1); },
  setSearchFilter: (search: string) => { set({ filterSearch: search, currentPage: 1 }); get().fetchList(1); },
  setPage: (page: number) => { get().fetchList(page); },

  resetFilters: () => {
    set({ filterRecipient: '', filterState: '', filterSearch: '', currentPage: 1 });
    get().fetchList(1);
  },

  submitCreate: async (data: BusinessFormData) => {
    set({ submitting: true });
    try {
      const res = await createBusiness(data);
      if (res.status === 'success') { await get().fetchList(1); return true; }
      return false;
    } catch {
      return false;
    } finally {
      set({ submitting: false });
    }
  },

  updateInfo: async (id: number, data: BusinessUpdateData) => {
    const result = await updateBusiness(id, data);
    if (result.updated) await get().fetchList();
    return result;
  },

  remove: async (id: number) => {
    try {
      await deleteBusiness(id);
      await get().fetchList();
      return true;
    } catch {
      return false;
    }
  },
}));
