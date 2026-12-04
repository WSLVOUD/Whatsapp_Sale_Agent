import { create } from 'zustand';
import type { Clue, ClueFormData, ClueUpdateData } from '../types';
import { fetchClueList, createClue, updateClue } from '../api';
import { PAGE_SIZE } from '../constants';

interface ClueState {
  // ---- 数据 ----
  clues: Clue[];
  totalCount: number;
  currentPage: number;
  totalPages: number;
  filterOwner: string;
  loading: boolean;
  submitting: boolean;

  // ---- 操作 ----
  fetchClues: (page?: number, owner?: string) => Promise<void>;
  setFilter: (owner: string) => void;
  setPage: (page: number) => void;
  submitCreate: (data: ClueFormData) => Promise<boolean>;
  updateClueInfo: (id: number, data: ClueUpdateData) => Promise<{ status: string; message: string; updated: boolean }>;
}

export const useClueStore = create<ClueState>((set, get) => ({
  clues: [],
  totalCount: 0,
  currentPage: 1,
  totalPages: 1,
  filterOwner: '',
  loading: false,
  submitting: false,

  fetchClues: async (page?: number, owner?: string) => {
    const p = page ?? get().currentPage;
    const o = owner !== undefined ? owner : get().filterOwner;

    set({ loading: true, currentPage: p, filterOwner: o });

    try {
      const res = await fetchClueList({ page: p, page_size: PAGE_SIZE, owner: o || undefined });
      set({
        clues: res.data ?? [],
        totalCount: res.total_count ?? 0,
        totalPages: res.total_pages ?? 1,
        currentPage: res.page ?? p,
      });
    } catch {
      set({ clues: [] });
    } finally {
      set({ loading: false });
    }
  },

  setFilter: (owner: string) => {
    set({ filterOwner: owner, currentPage: 1 });
    get().fetchClues(1, owner);
  },

  setPage: (page: number) => {
    get().fetchClues(page);
  },

  submitCreate: async (data: ClueFormData): Promise<boolean> => {
    set({ submitting: true });
    try {
      const res = await createClue(data);
      if (res.status === 'success') {
        await get().fetchClues(1);
        return true;
      }
      return false;
    } catch {
      return false;
    } finally {
      set({ submitting: false });
    }
  },

  updateClueInfo: async (id: number, data: ClueUpdateData) => {
    const result = await updateClue(id, data);
    if (result.updated) {
      await get().fetchClues();
    }
    return result;
  },
}));
