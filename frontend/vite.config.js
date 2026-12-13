import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// En développement, Vite fait passer les appels /v1 vers la gateway Traefik (port 8080).
// Le navigateur ne parle qu'à un seul site (localhost:5173) : pas de blocage CORS.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/v1': 'http://localhost:8080',
    },
  },
})
