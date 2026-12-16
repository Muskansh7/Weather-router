import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// In dev, /api is proxied to Django; in production Django serves this build.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
  // maplibre-gl alone is ~1 MB minified.
  build: { chunkSizeWarningLimit: 1400 },
})
