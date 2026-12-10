import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import { mockApiPlugin } from './mock/plugin';

// VITE_MOCK=1 serves a realistic in-memory demo API at /api (dev only, no backend needed).
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const mock = env.VITE_MOCK === '1' || process.env.VITE_MOCK === '1';
  return {
    plugins: [react(), ...(mock ? [mockApiPlugin()] : [])],
    server: {
      host: '127.0.0.1',
      port: 5173,
      proxy: mock ? undefined : { '/api': { target: 'http://127.0.0.1:8765', changeOrigin: false } },
    },
    build: { outDir: 'dist', emptyOutDir: true, sourcemap: false, chunkSizeWarningLimit: 900 },
  };
});
