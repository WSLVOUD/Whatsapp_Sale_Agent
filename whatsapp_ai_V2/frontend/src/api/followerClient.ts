/** 6003 Agent 服务的独立 axios 实例（Phase 9 · Batch 1）。 */
import axios from 'axios';
import { FOLLOWER_BASE, API_TIMEOUT } from './config';

const followerClient = axios.create({
  baseURL: FOLLOWER_BASE,
  timeout: API_TIMEOUT,
  headers: { 'Content-Type': 'application/json' },
});

followerClient.interceptors.request.use((config) => {
  const token = localStorage.getItem('token');
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

export default followerClient;
