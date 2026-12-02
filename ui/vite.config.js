import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The UI always calls /api/... (same-origin). On Vercel that is ui/api/index.py;
// in dev it is proxied to the local Flask server (python3 api/server.py, :5001),
// which serves the same routes without the /api prefix.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': { target: 'http://localhost:5001', rewrite: path => path.replace(/^\/api/, '') },
    },
  },
})
