import { fileURLToPath } from 'node:url';
import { svelte } from '@sveltejs/vite-plugin-svelte';
import { defineConfig } from 'vitest/config';

// The build lands in the Python package so the console serves it without Node.
const outDir = fileURLToPath(new URL('../src/ozagia/console_web', import.meta.url));

export default defineConfig(({ mode }) => ({
  plugins: [svelte()],
  // Tests resolve Svelte's browser build so components mount in jsdom.
  resolve: mode === 'test' ? { conditions: ['browser'] } : undefined,
  build: {
    outDir,
    emptyOutDir: true,
    assetsDir: 'assets',
    sourcemap: false,
    // Keep every asset a same-origin file; the CSP allows no inline code.
    assetsInlineLimit: 0,
    modulePreload: { polyfill: false },
    target: 'es2022',
  },
  server: {
    // `npm run dev` proxies the API to a console started with --port 8765.
    proxy: { '/api': 'http://127.0.0.1:8765', '/classic': 'http://127.0.0.1:8765' },
  },
  test: {
    environment: 'jsdom',
    include: ['tests/**/*.test.ts'],
  },
}));
