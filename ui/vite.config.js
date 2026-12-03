import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The UI always calls /api/... (same-origin). On Vercel that is ui/api/index.py;
// in dev the same app runs locally (python3 ui/api/index.py, :5001).
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': { target: 'http://localhost:5001' },
    },
  },
})
