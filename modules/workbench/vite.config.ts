import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  base: '/static/workbench/',
  plugins: [react()],
  build: {
    outDir: '../../static/workbench',
    emptyOutDir: true,
    manifest: true,
  },
  server: {
    proxy: {
      '/login': 'http://127.0.0.1:5179',
      '/workbench/logout': 'http://127.0.0.1:5179',
    },
  },
})
