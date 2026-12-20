import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 15174,
    proxy: {
      '/api': { target: 'http://127.0.0.1:18000', changeOrigin: true },
      '/uploads': { target: 'http://127.0.0.1:18000', changeOrigin: true }
    }
  }
})
