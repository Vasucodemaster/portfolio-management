import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// `npm run dev` serves the UI on :5173 and forwards /api to the Python backend (python -m pms.server, :8000).
const backend = process.env.PMS_API ?? 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { '/api': backend } },
  build: { outDir: 'dist', chunkSizeWarningLimit: 1200 },
})
