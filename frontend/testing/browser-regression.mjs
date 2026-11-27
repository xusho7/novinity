import { execFile } from 'node:child_process'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { promisify } from 'node:util'
import { createServer } from 'vite'

const chrome = process.env.CHROME_BIN ?? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
const variant = process.argv[2] ?? 'mock'
if (!['mock', 'normal-enabled', 'normal-disabled', 'discovery-only', 'demo', 'demo-nvidia'].includes(variant)) {
  throw new Error('Choose mock, normal-enabled, normal-disabled, discovery-only, demo, or demo-nvidia.')
}
const profile = await mkdtemp(join(tmpdir(), 'careerforge-browser-'))
if (variant !== 'mock') {
  for (const flag of ['DISCOVERY', 'MATCHING', 'ROADMAP']) {
    process.env[`VITE_CAREERFORGE_LIVE_JOB_${flag}`] = String(
      variant === 'normal-enabled' || (variant === 'discovery-only' && flag === 'DISCOVERY') ||
      (variant === 'demo-nvidia' && flag === 'ROADMAP'),
    )
  }
  process.env.VITE_CAREERFORGE_LIVE_AI = String(variant === 'normal-enabled')
  process.env.VITE_CAREERFORGE_DEV_DEMO_NVIDIA_ROADMAP = String(variant === 'demo-nvidia')
  delete process.env.VITE_SUPABASE_URL
  delete process.env.VITE_SUPABASE_PUBLISHABLE_KEY
}
const server = await createServer({
  configFile: variant === 'mock' ? './vite.mock.config.js' : './vite.config.js',
  ...(variant !== 'mock' && { envDir: profile }),
  server: { host: '127.0.0.1', port: 0, strictPort: false, hmr: false, watch: null },
  plugins: [{
    name: 'careerforge-browser-regression',
    configureServer(vite) {
      vite.middlewares.use('/__browser_regression', async (_request, response, next) => {
        response.setHeader('Content-Type', 'text/html')
        try {
          response.end(await vite.transformIndexHtml('/__browser_regression',
            `<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
            <body data-variant="${variant}"><div id="root"></div><pre id="test-result">PENDING</pre>
            <script type="module" src="/testing/browser-scenarios.js"></script></body></html>`))
        } catch (error) {
          next(error)
        }
      })
    },
  }],
})

try {
  await server.listen()
  const { port } = server.httpServer.address()
  for (const [viewport, width] of [['desktop', 1200], ['tablet', 820], ['mobile', 500]]) {
    const { stdout } = await promisify(execFile)(chrome, [
      '--headless', '--disable-background-networking', '--disable-sync', '--disable-extensions',
      '--no-first-run', `--user-data-dir=${profile}`, `--window-size=${width},900`,
      '--virtual-time-budget=15000', '--dump-dom', `http://127.0.0.1:${port}/__browser_regression`,
    ], { timeout: 30_000, maxBuffer: 2_000_000 })
    const result = stdout.match(/<pre id="test-result">([^<]*)<\/pre>/)?.[1]
    if (result !== 'PASS') throw new Error(`${viewport} browser regression did not pass: ${result ?? 'missing result'}`)
    console.log(`${viewport} browser regression passed (${variant}, mocked network).`)
  }
} finally {
  await server.close()
  await rm(profile, { recursive: true, force: true, maxRetries: 3 })
}
