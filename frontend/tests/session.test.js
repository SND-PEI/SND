import test from 'node:test'
import assert from 'node:assert/strict'
import { login, logout, getSession, subscribeSession } from '../src/utils/session.js'

test('login shares an in-memory session and logout revokes it', async () => {
  const original = globalThis.fetch
  let calls = 0
  let updates = 0
  const unsubscribe = subscribeSession(() => updates++)
  globalThis.fetch = async (url, options) => {
    calls++
    assert.equal(options.credentials, 'omit')
    if (url === '/api/auth/login') {
      assert.deepEqual(JSON.parse(options.body), { email: 'user@example.test', password: 'test-password' })
      return { ok: true, status: 200, json: async () => ({ access_token: 'test-session' }) }
    }
    assert.equal(url, '/api/auth/logout')
    assert.equal(options.headers.Authorization, 'Bearer test-session')
    return { ok: true, status: 204 }
  }
  try {
    await login('user@example.test', 'test-password')
    assert.deepEqual(getSession(), { token: 'test-session', email: 'user@example.test' })
    await logout()
    assert.equal(getSession().token, '')
    assert.equal(calls, 2)
    assert.equal(updates, 2)
  } finally {
    unsubscribe()
    globalThis.fetch = original
  }
})

test('invalid credentials do not establish a session or expose server detail', async () => {
  const original = globalThis.fetch
  globalThis.fetch = async () => ({ ok: false, status: 401, json: async () => ({ detail: 'private details' }) })
  try {
    await assert.rejects(login('user@example.test', 'wrong'), /Invalid email or password/)
    assert.equal(getSession().token, '')
  } finally {
    globalThis.fetch = original
  }
})
