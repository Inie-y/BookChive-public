import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  root: '.',
  base: '/assets/',
  publicDir: 'public',
  // The build this bundle is: the device's library cache (design/data/libraryCache.ts) belongs to the build that wrote it.
  define: { __BUILD_ID__: JSON.stringify(String(Date.now())) },
  build: {
    outDir: 'web/assets',
    emptyOutDir: true,
    rollupOptions: {
      input: 'design/main.tsx',
      output: {
        entryFileNames: 'app.js',
        chunkFileNames: '[name]-[hash].js',
        assetFileNames: '[name][extname]',
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://localhost:8764',
      '/reader': 'http://localhost:8764',
    },
  },
})