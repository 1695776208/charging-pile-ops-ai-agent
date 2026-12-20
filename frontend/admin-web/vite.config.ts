import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 15173,
    proxy: {
      '/api': { target: 'http://127.0.0.1:18000', changeOrigin: true, ws: true },
      '/uploads': { target: 'http://127.0.0.1:18000', changeOrigin: true },
      '/reports': { target: 'http://127.0.0.1:18000', changeOrigin: true },
      '/metrics': { target: 'http://127.0.0.1:18000', changeOrigin: true },
      '/health': { target: 'http://127.0.0.1:18000', changeOrigin: true }
    }
  }
})
