import { createClient } from '@supabase/supabase-js'
import { frontendSetting } from '../../services/novinityConfig.js'

const projectUrl = import.meta.env.VITE_SUPABASE_URL?.trim().replace(/\/$/, '')
const publishableKey = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY?.trim()

// Capture the callback before the SDK removes the URL fragment.
export const recoveryCallback = new URLSearchParams(window.location.hash.slice(1)).get('type') === 'recovery'

// Only the loopback mock Vite config defines this flag.
function localMockClient() {
  const listeners = new Set()
  const fixture = { user: { id: 'local-demo' }, access_token: 'novinity-local-demo' }
  let session = null

  function notify(event, next) {
    session = next
    for (const listener of listeners) listener(event, session)
    return { error: null }
  }

  return { auth: {
    onAuthStateChange(listener) {
      listeners.add(listener)
      queueMicrotask(() => {
        if (listeners.has(listener)) listener('INITIAL_SESSION', session)
      })
      return { data: { subscription: { unsubscribe: () => listeners.delete(listener) } } }
    },
    async signInWithPassword({ email, password }) {
      if (email !== 'demo@example.test' || password !== 'novinity-demo') return { error: true }
      return notify('SIGNED_IN', fixture)
    },
    async signOut() { return notify('SIGNED_OUT', null) },
    async signInWithOAuth() { return notify('SIGNED_IN', fixture) },
    async signUp() { return { error: true } },
    async resetPasswordForEmail() { return { error: null } },
  } }
}

const hostedAuthConfigured = /^https:\/\/[a-z0-9]{20}\.supabase\.co$/.test(projectUrl ?? '') &&
  publishableKey?.startsWith('sb_publishable_')

export const supabase = import.meta.env.DEV && frontendSetting(import.meta.env, 'MOCK_ANALYSIS', '') === true
  ? localMockClient()
  : hostedAuthConfigured ? createClient(projectUrl, publishableKey) : null

// The SDK can emit the callback before React mounts.
let pendingRecoverySession
supabase?.auth.onAuthStateChange((event, session) => {
  if (event === 'PASSWORD_RECOVERY') pendingRecoverySession = session?.access_token
  if (event === 'SIGNED_OUT' || event === 'SIGNED_IN') pendingRecoverySession = undefined
})

export function takeRecoveryEvent(auth, session) {
  if (auth !== supabase?.auth || !pendingRecoverySession || pendingRecoverySession !== session?.access_token) return false
  pendingRecoverySession = undefined
  return true
}
