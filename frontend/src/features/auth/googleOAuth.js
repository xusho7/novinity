export const googleCallbackPath = '/auth/callback'
export const googleRetryMessage = 'Google sign-in could not be completed. Try again or log in with email.'

export function googleOAuthOptions(origin) {
  return { provider: 'google', options: { redirectTo: new URL(googleCallbackPath, origin).href } }
}

export function googleCallback(location) {
  if (location.pathname !== googleCallbackPath) return null
  const query = new URLSearchParams(location.search)
  const fragment = new URLSearchParams(location.hash.slice(1))
  const errors = [query, fragment].filter((params) =>
    ['error', 'error_code', 'error_description'].some((key) => params.has(key)))
  const denied = errors.some((params) => params.get('error') === 'access_denied' ||
    params.get('error_code') === 'access_denied')
  return {
    error: denied ? 'Google sign-in was cancelled or denied. Try again or log in with email.'
      : errors.length ? googleRetryMessage : '',
  }
}
