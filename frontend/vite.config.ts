import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    // In dev, /api/* calls are proxied straight to the backend (uvicorn,
    // port 8000). Frontend code always uses relative '/api/...' paths; in a
    // production build the CORS/base-URL switch happens only through an env
    // var (VITE_API_BASE_URL), with no code change.
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
