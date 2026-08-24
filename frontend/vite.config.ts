import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The browser talks to the backend through the `/api` prefix. In dev, Vite proxies it to
// the FastAPI app on :8000 (so there's no CORS to configure); in prod, nginx does the same.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
