import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The finished page goes into the Python package, so other computers do not need Node.js.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: { outDir: '../trafficlens/static', emptyOutDir: true, chunkSizeWarningLimit: 900 },
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
})
