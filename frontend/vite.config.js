import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const { DEV_API_TARGET } = loadEnv(mode, process.cwd(), 'DEV_API_')
  if (process.env.VERCEL && mode === 'production') {
    const base = process.env.VITE_API_BASE_URL || ''
    if (!/^https:\/\/[a-z0-9.-]+$/.test(base) || new URL(base).origin !== base) {
      throw new Error('Set VITE_API_BASE_URL to the HTTPS backend origin without a trailing slash.')
    }
  }
  const target = DEV_API_TARGET || 'http://127.0.0.1:8000'
  return {
    plugins: [react()],
    server: { proxy: { '/api': { target }, '/health': { target } } },
  }
})
