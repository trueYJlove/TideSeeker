import react from '@vitejs/plugin-react';
import { externalizeDepsPlugin, defineConfig } from 'electron-vite';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { productionRendererPolicy } from './electron/renderer-policy';

const appRoot = dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  main: {
    plugins: [externalizeDepsPlugin()],
    build: { rollupOptions: { input: resolve(appRoot, 'electron/main.ts') } },
  },
  preload: {
    plugins: [externalizeDepsPlugin()],
    build: {
      rollupOptions: {
        input: resolve(appRoot, 'electron/preload.ts'),
        output: { format: 'cjs' },
      },
    },
  },
  renderer: {
    root: resolve(appRoot, 'src/renderer'),
    plugins: [react(), {
      name: 'production-renderer-csp',
      apply: 'build',
      transformIndexHtml: {
        order: 'post',
        handler: () => [{
          tag: 'meta',
          attrs: { 'http-equiv': 'Content-Security-Policy', content: productionRendererPolicy },
          injectTo: 'head-prepend',
        }],
      },
    }],
    resolve: { alias: { '@': resolve(appRoot, 'src/renderer') } },
    server: { host: '127.0.0.1', port: 5173, strictPort: true },
  },
});
