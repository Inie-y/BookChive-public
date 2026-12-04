import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The code that decides what a cached library row holds. The list kept on a device (design/data/libraryCache.ts) survives
// a new build and is thrown away only when one of these files changes.
const ROW_SHAPE_FILES = ['design/data/normalizeBook.ts', 'design/data/comments.ts']
const rowShape = createHash('sha256')
  .update(ROW_SHAPE_FILES.map(f => readFileSync(new URL(f, import.meta.url), 'utf8').replace(/\r\n/g, '\n')).join('\0'))
  .digest('hex').slice(0, 16)

export default defineConfig({
  plugins: [react()],
  root: '.',
  base: '/assets/',
  publicDir: 'public',
  define: { __ROW_SHAPE__: JSON.stringify(rowShape) },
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