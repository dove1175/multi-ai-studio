import { fileURLToPath } from 'node:url';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

// Server-side configuration only. No API keys, DB settings, or root .env loading.
const port = Number(process.env.STUDIO_API_PORT ?? '8000');
if (!Number.isInteger(port) || port < 1 || port > 65535) {
  throw new Error('STUDIO_API_PORT must be an integer from 1 to 65535.');
}
const proxy = {
  '/api': {
    target: `http://127.0.0.1:${port}`,
    // Preserve Host + Origin so the backend's local same-origin guard stays active.
    changeOrigin: false,
    rewrite: (path: string) => path.replace(/^\/api(?=\/|$)/, ''),
  },
};

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    cors: false,
    fs: { strict: true, allow: [fileURLToPath(new URL('.', import.meta.url))] },
    proxy,
  },
  preview: { host: '127.0.0.1', port: 4173, strictPort: true, cors: false, proxy },
  build: { sourcemap: false },
  test: {
    // Pixel SVG DOM tests compete for CPU on local Windows development machines.
    fileParallelism: false,
    maxWorkers: 1,
    environment: 'jsdom',
    environmentOptions: { jsdom: { url: 'http://127.0.0.1:5173' } },
    setupFiles: ['./src/test/setup.ts'],
    clearMocks: true,
    restoreMocks: true,
  },
});
