// Revocable backend session, held only in memory (never browser storage).
let session = { token: '', email: '' }
const listeners = new Set()

export const getSession = () => session
export function subscribeSession(listener) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}
function updateSession(value) {
  session = value
  listeners.forEach(listener => listener())
}

export async function authRequest(path, body, token = '') {
  const response = await fetch(`/api/auth/${path}`, {
    method: 'POST', credentials: 'omit', cache: 'no-store',
    headers: {
      ...(body ? { 'Content-Type': 'application/json' } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    ...(body ? { body: JSON.stringify(body) } : {}),
  })
  if (!response.ok) {
    throw new Error(response.status === 401 ? 'Invalid email or password.' :
      response.status === 409 ? 'This email is already registered.' : 'Authentication service unavailable. Please try again.')
  }
  return response.status === 204 ? null : response.json()
}

export async function login(email, password) {
  const result = await authRequest('login', { email, password })
  if (!result.access_token) throw new Error('Invalid authentication response.')
  updateSession({ token: result.access_token, email })
}

export async function logout() {
  const token = session.token
  updateSession({ token: '', email: '' })
  if (token) await authRequest('logout', null, token)
}
