import client from './client';
import type { ApiResponse, Clue, ClueFormData, ClueQuery, ClueUpdateData } from '../types';

/**
 * 查询线索列表（分页 + 可选负责人筛选）
 * GET /inquiry/clues?page=1&page_size=100&owner=xxx
 */
export async function fetchClueList(query: ClueQuery): Promise<ApiResponse<Clue[]>> {
  const params: Record<string, string | number> = {
    page: query.page,
    page_size: query.page_size,
  };
  if (query.owner) {
    params.owner = query.owner;
  }
  const res = await client.get<ApiResponse<Clue[]>>('/inquiry/clues', { params });
  return res.data;
}

/**
 * 创建新线索
 * POST /inquiry/clue
 */
export async function createClue(data: ClueFormData): Promise<ApiResponse<Clue>> {
  const res = await client.post<ApiResponse<Clue>>('/inquiry/clue', data);
  return res.data;
}

/**
 * 更新线索信息
 * PUT /inquiry/clue/{id}
 */
export async function updateClue(
  id: number,
  data: ClueUpdateData,
): Promise<{ status: string; message: string; updated: boolean }> {
  const res = await client.put<{ status: string; message: string; updated: boolean }>(
    `/inquiry/clue/${id}`,
    data,
  );
  return res.data;
}
