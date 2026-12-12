import test from 'node:test'
import assert from 'node:assert/strict'
import { loginUser, logoutUser, registerUser } from '../src/api/auth.js'
import { apiRequest } from '../src/api/client.js'
import { diagnosisRequest } from '../src/components/diagnosis/api.js'
import { browserSession } from './helpers/session-storage.js'

test('login, profile and Diagnosis share one token, and logout revokes that token', async t => {
  const storage = browserSession(t)
  const paths = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    paths.push(url)
    if (url === '/api/auth/login') {
      assert.deepEqual(JSON.parse(options.body), { email: 'user@example.test', password: 'test-password' })
      assert.equal(options.headers.Authorization, undefined)
      return { ok: true, status: 200, json: async () => ({ access_token: 'test-session' }) }
    }
    assert.equal(options.headers.Authorization, 'Bearer test-session')
    if (url === '/api/auth/logout') {
      assert.equal(options.method, 'POST')
      return { ok: true, status: 204 }
    }
    return { ok: true, status: 200, json: async () => [] }
  })

  const result = await loginUser('user@example.test', 'test-password')
  // LoginPage stores the backend token; the shared client owns request authentication.
  storage.setItem('snd_access_token', result.access_token)
  await apiRequest('/users/me')
  await diagnosisRequest('/deployments')
  await logoutUser()
  storage.removeItem('snd_access_token')

  assert.equal(storage.getItem('snd_access_token'), null)
  assert.deepEqual(paths, ['/api/auth/login', '/api/users/me', '/api/deployments', '/api/auth/logout'])
})

test('invalid credentials do not establish a session or expose server detail', async t => {
  const storage = browserSession(t)
  t.mock.method(globalThis, 'fetch', async () => ({
    ok: false, status: 401,
    json: async () => { throw new Error('Private error bodies must not be read') },
  }))
  await assert.rejects(loginUser('user@example.test', 'wrong'), {
    message: 'API request failed: 401', status: 401,
  })
  assert.equal(storage.getItem('snd_access_token'), null)
})

test('registration uses the shared auth API without requiring a session', async t => {
  browserSession(t)
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/auth/register')
    assert.equal(options.headers.Authorization, undefined)
    assert.deepEqual(JSON.parse(options.body), { email: 'new@example.test', password: 'test-password' })
    return { ok: true, status: 201, json: async () => ({ id: 'new-user' }) }
  })
  assert.deepEqual(await registerUser('new@example.test', 'test-password'), { id: 'new-user' })
})
