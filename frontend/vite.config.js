import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const { DEV_API_TARGET } = loadEnv(mode, process.cwd(), 'DEV_API_')
  const target = DEV_API_TARGET || 'http://127.0.0.1:8000'
  return {
    plugins: [react()],
    server: { proxy: { '/api': { target }, '/health': { target } } },
  }
})
