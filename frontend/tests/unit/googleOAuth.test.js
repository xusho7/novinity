import assert from 'node:assert/strict'
import test from 'node:test'
import { googleCallback, googleOAuthOptions, googleRetryMessage } from '../../src/features/auth/googleOAuth.js'

test('Google OAuth uses a fixed callback on the current origin', () => {
  assert.deepEqual(googleOAuthOptions('http://localhost:5173'), {
    provider: 'google', options: { redirectTo: 'http://localhost:5173/auth/callback' },
  })
  assert.equal(googleOAuthOptions('https://career.example.test').options.redirectTo,
    'https://career.example.test/auth/callback')
})

test('Only the Google callback route is consumed and recovery remains separate', () => {
  assert.deepEqual(googleCallback(new URL('https://career.example.test/auth/callback#access_token=fixture')),
    { error: '' })
  assert.equal(googleCallback(new URL('https://career.example.test/reset-password#error=access_denied')), null)
  assert.equal(googleCallback(new URL('https://career.example.test/?next=/auth/callback')), null)
})

test('Callback errors ignore provider details and any requested destination', () => {
  const origin = 'https://career.example.test/auth/callback'
  assert.match(googleCallback(new URL(origin + '#error=access_denied&error_description=private')).error, /cancelled or denied/)
  assert.deepEqual(googleCallback(new URL(origin + '?error_code=session_expired&next=https://elsewhere.test')), {
    error: googleRetryMessage,
  })
})
