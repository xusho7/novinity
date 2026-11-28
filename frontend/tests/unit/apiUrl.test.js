import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { apiUrl } from '../../src/services/apiUrl.js'

test('local API requests stay relative to the Vite proxy', () => {
  assert.equal(apiUrl('/applications'), '/applications')
  assert.equal(apiUrl('/resume/workflow/discovery/search?demo=true', ''), '/resume/workflow/discovery/search?demo=true')
})

test('production routes retain their paths and query on the configured HTTPS origin', () => {
  assert.equal(apiUrl('/applications/42', 'https://backend.example'), 'https://backend.example/applications/42')
  assert.equal(apiUrl('/resume/review?mode=keep', 'https://backend.example/'), 'https://backend.example/resume/review?mode=keep')
})

test('an API request path cannot redirect the bearer token to another origin', () => {
  for (const path of ['https://other.example', '//other.example', '/\\other.example', '/\t/other.example']) {
    assert.throws(() => apiUrl(path), /root-relative/)
    assert.throws(() => apiUrl(path, 'https://backend.example'), /root-relative/)
  }
})

test('invalid API origins fail instead of sending a request', () => {
  for (const origin of ['http://backend.example', 'https://backend.example/api', 'https://backend.example?x=1', 'https://user@backend.example']) {
    assert.throws(() => apiUrl('/applications', origin), /HTTPS origin/)
  }
})

test('Static Web Apps serves React deep links and excludes missing built assets', () => {
  const config = JSON.parse(readFileSync(new URL('../../public/staticwebapp.config.json', import.meta.url), 'utf8'))
  assert.deepEqual(config.navigationFallback, { rewrite: '/index.html', exclude: ['/assets/*'] })
})
