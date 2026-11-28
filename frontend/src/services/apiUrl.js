export function apiUrl(path, baseUrl = '') {
  // Keep the session token on the configured API origin (or the Vite proxy).
  if (!path.startsWith('/') || /^\/[\/\\]|[\\\s]/.test(path)) {
    throw new Error('Expected a root-relative API path.')
  }
  if (!baseUrl) return path

  let url
  try {
    url = new URL(baseUrl)
  } catch {
    throw new Error('VITE_NOVINITY_API_BASE_URL must be an HTTPS origin.')
  }
  if (url.protocol !== 'https:' || ![url.origin, url.origin + '/'].includes(baseUrl)) {
    throw new Error('VITE_NOVINITY_API_BASE_URL must be an HTTPS origin.')
  }
  return url.origin + path
}
