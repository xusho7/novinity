import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const target = 'http://127.0.0.1:8001'
const prefix = '/__careerforge_mock'

export function mockBackendGuard(fetchReady = fetch) {
  return async (request, response, next) => {
    const path = new URL(request.url, 'http://localhost').pathname
    if (!/^\/(resume|applications)(\/|$)/.test(path)) {
      next()
      return
    }

    let ready = false
    try {
      const check = await fetchReady(`${target}${prefix}/ready`, {
        redirect: 'error', signal: AbortSignal.timeout(1500),
      })
      ready = check.ok && (await check.json()).mode === 'careerforge-resume-mock-v2'
    } catch {
      // A missing, wrong, or redirecting server must never receive the request.
    }
    if (ready) {
      next()
      return
    }
    response.writeHead(503, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' })
    response.end(JSON.stringify({ detail: 'Start or restart the local mock resume server, then try again.' }))
  }
}

export default defineConfig(({ command, isPreview }) => {
  if (command !== 'serve' || isPreview) {
    throw new Error('The mock resume config is only for the local Vite development server.')
  }
  return {
    plugins: [
      react(),
      {
        name: 'careerforge-mock-backend-guard',
        configureServer(server) {
          server.middlewares.use(mockBackendGuard())
        },
      },
    ],
    define: { 'import.meta.env.CAREERFORGE_MOCK_ANALYSIS': 'true' },
    server: {
      host: '127.0.0.1',
      port: 5174,
      strictPort: true,
      proxy: {
        '^/(resume|applications)(/|\\?|$)': {
          target,
          changeOrigin: true,
          rewrite: (path) => prefix + path,
        },
      },
    },
  }
})
