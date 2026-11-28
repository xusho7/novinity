import { useEffect, useRef, useState } from 'react'
import { recoveryCallback, supabase, takeRecoveryEvent } from './supabaseClient.js'
import { googleOAuthOptions, googleRetryMessage } from './googleOAuth.js'

import { apiUrl } from '../../services/apiUrl.js'
import { readMigratedStorage } from '../../services/browserStorage.js'

const recoveryMarker = 'novinity-password-recovery'
const legacyRecoveryMarker = 'careerforge-password-recovery'
const passwordMinimum = 'Password must contain at least 12 characters.'

export function useApplicationSession(auth = supabase?.auth) {
  const [ready, setReady] = useState(!auth)
  const [account, setAccount] = useState(null)
  const [recovery, setRecovery] = useState(() =>
    window.location.pathname === '/reset-password' || recoveryCallback ||
    readMigratedStorage(localStorage, recoveryMarker, legacyRecoveryMarker) ? (auth ? 'checking' : 'invalid') : null,
  )
  const [resetComplete, setResetComplete] = useState(null)

  useEffect(() => {
    if (!auth) return
    let current = null
    let active = true
    let recovering = !resetComplete && recovery !== null
    let recoveryUser = null
    const { data: { subscription } } = auth.onAuthStateChange((event, session) => {
      if (!active) return
      const userId = session?.user?.id
      const capturedRecovery = takeRecoveryEvent(auth, session)
      if (event === 'PASSWORD_RECOVERY' || capturedRecovery) {
        recovering = true
        recoveryUser = userId
        localStorage.setItem(recoveryMarker, '1')
        current?.controller.abort()
        current = null
        setAccount(null)
      }
      if (recovering) {
        if (window.location.pathname !== '/reset-password' || window.location.search || window.location.hash) {
          window.history.replaceState(window.history.state, '', '/reset-password')
        }
        if (userId !== recoveryUser && event !== 'INITIAL_SESSION') recoveryUser = null
        setRecovery(userId && userId === recoveryUser ? 'valid' : 'invalid')
        setReady(true)
        return
      }
      if (current && current.id === userId) {
        current.accessToken = session.access_token
      } else {
        current?.controller.abort()
        if (userId) {
          const controller = new AbortController()
          const next = {
            id: userId,
            accessToken: session.access_token,
            controller,
            request(path, options = {}) {
              const headers = new Headers(options.headers)
              headers.set('Authorization', `Bearer ${next.accessToken}`)
              return fetch(apiUrl(path, import.meta.env.VITE_NOVINITY_API_BASE_URL), {
                ...options, headers, redirect: 'error',
                signal: options.signal
                  ? AbortSignal.any([controller.signal, options.signal])
                  : controller.signal,
              })
            },
          }
          current = next
        } else {
          current = null
        }
        setAccount(current)
      }
      setReady(true)
    })
    return () => {
      active = false
      subscription.unsubscribe()
      current?.controller.abort()
    }
  }, [auth, resetComplete])

  async function leaveRecovery(completed) {
    const result = await auth?.signOut({ scope: 'local' })
    const error = result?.error
    if (error) throw error
    localStorage.removeItem(recoveryMarker)
    localStorage.removeItem(legacyRecoveryMarker)
    window.history.replaceState(window.history.state, '', '/#/applications')
    setRecovery(null)
    setResetComplete(completed ? 'complete' : 'request')
  }

  return { ready, account, recovery, leaveRecovery, resetComplete }
}

export function ApplicationSignIn({ auth = supabase?.auth, ready, resetComplete, initialView = 'login', initialError = '', onAuthViewChange }) {
  const [view, setView] = useState(resetComplete === 'request' ? 'forgot' : initialView)
  const signingUp = view === 'signup'
  const [passwordError, setPasswordError] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(initialError)
  const [message, setMessage] = useState(resetComplete === 'complete' ? 'Password updated. Log in with your new password.' : '')
  const googlePending = useRef(false)

  useEffect(() => {
    function restoreControls(event) {
      if (event.persisted && googlePending.current) {
        googlePending.current = false
        setBusy(false)
        setMessage('')
      }
    }
    window.addEventListener('pageshow', restoreControls)
    return () => window.removeEventListener('pageshow', restoreControls)
  }, [])

  async function continueWithGoogle() {
    if (!auth || busy || googlePending.current) return
    googlePending.current = true
    setBusy(true)
    setError('')
    setPasswordError('')
    setMessage('Opening Google sign-in…')
    try {
      const { error: failure } = await auth.signInWithOAuth(googleOAuthOptions(window.location.origin))
      if (failure) throw failure
    } catch {
      googlePending.current = false
      setBusy(false)
      setMessage('')
      setError(googleRetryMessage)
    }
  }

  function switchView(next) {
    if (next !== 'forgot' && onAuthViewChange?.(next)) return
    setView(next)
    setPasswordError('')
    setError('')
    setMessage('')
  }

  async function submit(event) {
    event.preventDefault()
    if (!auth || busy || googlePending.current) return
    const fields = new FormData(event.currentTarget)
    const credentials = { email: fields.get('email').trim(), password: fields.get('password') }
    setError('')
    setMessage('')
    if (signingUp && [...credentials.password].length < 12) {
      setPasswordError('Enter at least 12 characters to create your account.')
      event.currentTarget.elements.namedItem('password').focus()
      return
    }
    setPasswordError('')
    setBusy(true)
    try {
      const { data, error: failure } = signingUp
        ? await auth.signUp({
          ...credentials,
          options: { emailRedirectTo: window.location.origin + window.location.pathname },
        })
        : await auth.signInWithPassword(credentials)
      if (failure) throw failure
      if (signingUp && !data.session) setMessage('Check your email for a confirmation link, then log in.')
    } catch {
      setError(signingUp ? 'Could not sign up. Check your email and password and try again.'
        : 'Could not log in. Check your email, password, and email confirmation.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="application-auth" aria-labelledby="application-sign-in">
      <h1 id="application-sign-in" tabIndex={-1}>
        {view === 'forgot' ? 'Forgot Password' : signingUp ? 'Sign Up' : 'Log In'}
      </h1>
      {!ready ? <p role="status">Checking your sign-in…</p> : !auth ? (
        <p role="status">Application sign-in is unavailable.</p>
      ) : view === 'forgot' ? <ForgotPassword auth={auth} onBack={() => switchView('login')} /> : (
        <>
          <div className="application-oauth">
            <button type="button" disabled={busy} onClick={continueWithGoogle}>
              <svg viewBox="0 0 18 18" width="18" height="18" aria-hidden="true" focusable="false">
                <path fill="#4285F4" d="M17.64 9.205c0-.638-.057-1.252-.164-1.841H9v3.481h4.844a4.14 4.14 0 0 1-1.796 2.715v2.258h2.909c1.702-1.567 2.683-3.874 2.683-6.613Z" />
                <path fill="#34A853" d="M9 18c2.43 0 4.468-.806 5.957-2.182l-2.909-2.258c-.806.54-1.838.859-3.048.859-2.344 0-4.327-1.583-5.035-3.71H.957v2.332A9 9 0 0 0 9 18Z" />
                <path fill="#FBBC05" d="M3.965 10.709A5.41 5.41 0 0 1 3.683 9c0-.593.102-1.169.282-1.709V4.959H.957a9 9 0 0 0 0 8.082l3.008-2.332Z" />
                <path fill="#EA4335" d="M9 3.581c1.321 0 2.507.454 3.44 1.346l2.581-2.581C13.464.893 11.426 0 9 0A9 9 0 0 0 .957 4.959l3.008 2.332C4.673 5.164 6.656 3.581 9 3.581Z" />
              </svg>
              <span>Continue with Google</span>
            </button>
          </div>
          <p className="application-auth-divider">or continue with email</p>
          <form key={String(signingUp)} className="application-form" onSubmit={submit}>
            <label>Email <input name="email" type="email" autoComplete="email" required disabled={busy} /></label>
            <label>
              Password
              <input
                name="password"
                type="password"
                autoComplete={signingUp ? 'new-password' : 'current-password'}
                required={!signingUp}
                disabled={busy}
                aria-invalid={passwordError ? true : undefined}
                aria-describedby={signingUp ? (passwordError ? 'signup-password-hint signup-password-error' : 'signup-password-hint') : undefined}
                onChange={() => setPasswordError('')}
              />
            </label>
            {signingUp && <p id="signup-password-hint">{passwordMinimum}</p>}
            {passwordError && <p id="signup-password-error" className="error" role="alert">{passwordError}</p>}
            {error && <p className="error" role="alert">{error}</p>}
            {message && <p role="status">{message}</p>}
            <div className="application-form-actions">
              <button type="submit" disabled={busy}>{signingUp ? 'Create Account' : 'Log In'}</button>
            </div>
          </form>
          <div className="application-auth-switch">
            <button type="button" disabled={busy} onClick={() => switchView(signingUp ? 'login' : 'signup')}>
              {signingUp ? 'Back to Log In' : 'Sign Up'}
            </button>
            {!signingUp && <a href="#/applications" onClick={(event) => {
              event.preventDefault()
              if (!busy) switchView('forgot')
            }}>Forgot password?</a>}
          </div>
        </>
      )}
    </section>
  )
}

function ForgotPassword({ auth, onBack }) {
  const [busy, setBusy] = useState(false)
  const [requested, setRequested] = useState(false)

  async function submit(event) {
    event.preventDefault()
    if (busy) return
    const form = event.currentTarget
    const email = new FormData(form).get('email').trim()
    setBusy(true)
    setRequested(false)
    try {
      await auth.resetPasswordForEmail(email, {
        redirectTo: new URL('/reset-password', window.location.origin).href,
      })
    } catch {
      // Use the same response for every address and provider outcome.
    } finally {
      form.reset()
      setBusy(false)
      setRequested(true)
    }
  }

  return (
    <>
      <form className="application-form" onSubmit={submit}>
        <label>Email <input name="email" type="email" autoComplete="email" required disabled={busy} /></label>
        {requested && <p role="status">If an account exists for that email, a reset link should arrive shortly. Check spam or try again later if needed.</p>}
        <div className="application-form-actions">
          <button type="submit" disabled={busy}>{busy ? 'Requesting…' : 'Send reset link'}</button>
        </div>
      </form>
      <div className="application-auth-switch">
        <button type="button" disabled={busy} onClick={onBack}>Back to Log In</button>
      </div>
    </>
  )
}

export function ResetPassword({ auth = supabase?.auth, recovery, leaveRecovery }) {
  const [busy, setBusy] = useState(false)
  const [updated, setUpdated] = useState(false)
  const [error, setError] = useState('')

  async function finish(completed) {
    try {
      await leaveRecovery(completed)
    } catch {
      setError('Could not end the recovery session. Try again.')
    }
  }

  async function submit(event) {
    event.preventDefault()
    if (busy || updated || recovery !== 'valid') return
    const form = event.currentTarget
    const fields = new FormData(form)
    const password = fields.get('password')
    const confirmation = fields.get('confirmation')
    if ([...password].length < 12 || [...confirmation].length < 12) {
      setError(passwordMinimum)
      return
    }
    if (password !== confirmation) {
      setError('The passwords must match.')
      return
    }
    setError('')
    setBusy(true)
    try {
      const { error: failure } = await auth.updateUser({ password })
      if (failure) throw failure
      form.reset()
      setUpdated(true)
      await finish(true)
    } catch {
      setError('Could not update your password. Try a different password or request a new reset link.')
    } finally {
      setBusy(false)
    }
  }

  async function exit() {
    setBusy(true)
    setError('')
    await finish(updated)
    setBusy(false)
  }

  return (
    <section className="application-auth" aria-labelledby="reset-password-heading">
      <h1 id="reset-password-heading">Reset Password</h1>
      {recovery === 'checking' ? <p role="status">Checking your reset link…</p> : (
        <>
          {updated ? <p className="success" role="status">Password updated.</p> : recovery === 'valid' ? (
            <form className="application-form" onSubmit={submit}>
              <p id="reset-password-hint">{passwordMinimum}</p>
              <label>New Password <input name="password" type="password" autoComplete="new-password"
                aria-describedby="reset-password-hint" disabled={busy} /></label>
              <label>Confirm Password <input name="confirmation" type="password" autoComplete="new-password"
                aria-describedby="reset-password-hint" disabled={busy} /></label>
              {error && <p role="alert" className="error">{error}</p>}
              <div className="application-form-actions">
                <button type="submit" disabled={busy}>{busy ? 'Updating…' : 'Update password'}</button>
              </div>
            </form>
          ) : <p role="alert">This reset link is invalid, expired, or already used.</p>}
          {error && (updated || recovery !== 'valid') && <p role="alert" className="error">{error}</p>}
          <div className="application-auth-switch">
            <button type="button" disabled={busy} onClick={exit}>
              {updated ? 'Back to Log In' : 'Request a new link'}
            </button>
          </div>
        </>
      )}
    </section>
  )
}

export function ApplicationSignOut({ auth = supabase?.auth }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function signOut() {
    setBusy(true)
    setError('')
    try {
      const { error: failure } = await auth.signOut({ scope: 'local' })
      if (failure) throw failure
    } catch {
      setError('Could not log out. Try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="application-sign-out">
      <button type="button" disabled={busy} onClick={signOut}>{busy ? 'Logging out…' : 'Log out'}</button>
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  )
}
