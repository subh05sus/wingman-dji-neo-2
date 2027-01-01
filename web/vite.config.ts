import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const app = 'http://127.0.0.1:4817'
export default defineConfig({
  plugins: [react()],
  build: { target: 'es2022', chunkSizeWarningLimit: 900 },
  server: { proxy: { '/api': app, '/media': app, '/rooms': app, '/ws': { target: app, ws: true } } },
})
