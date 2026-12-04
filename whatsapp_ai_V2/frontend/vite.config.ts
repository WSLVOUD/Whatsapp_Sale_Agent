import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/inquiry': {
        target: 'http://localhost:6001',
        changeOrigin: true,
      },
      '/api': {
        target: 'http://localhost:6001',
        changeOrigin: true,
      },
      '/db': {
        target: 'http://localhost:6001',
        changeOrigin: true,
      },
      '/follower': {
        target: 'http://localhost:6003',
        changeOrigin: true,
      },
      '/agents': {
        target: 'http://localhost:6003',
        changeOrigin: true,
      },
    },
  },
});
