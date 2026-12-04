/** Phase 9 · Batch 1：统一前端环境配置。 */

/** 6001/主后端（默认同源，开发环境由 Vite proxy 转发） */
export const API_BASE: string = (import.meta.env.VITE_API_BASE_URL as string) || '';

/** 6003 Agent 服务（开发环境走 Vite proxy；生产默认同主机 6003） */
export const FOLLOWER_BASE: string = (import.meta.env.VITE_FOLLOWER_API_BASE_URL as string)
  || (import.meta.env.DEV
    ? ''
    : `${window.location.protocol}//${window.location.hostname}:6003`);

export const API_TIMEOUT = Number(import.meta.env.VITE_API_TIMEOUT || 30000);
