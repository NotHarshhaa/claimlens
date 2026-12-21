import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// In dev, the UI runs on :5173 and forwards API calls to FastAPI on :8000.
const api = ['/auth', '/cases', '/actions', '/approvals', '/evidence', '/admin', '/health', '/metrics']

export default defineConfig({
  plugins: [react()],
  server: { proxy: Object.fromEntries(api.map((p) => [p, 'http://localhost:8000'])) },
})
