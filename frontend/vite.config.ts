import { defineConfig } from 'vite'

const backendUrl = 'http://127.0.0.1:8000'

export default defineConfig({
  server: {
    proxy: {
      '/sessions': backendUrl,
      '/inspections': backendUrl,
      '/assistant': backendUrl,
    },
  },
})
