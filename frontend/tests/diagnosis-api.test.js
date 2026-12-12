import test from 'node:test'
import assert from 'node:assert/strict'
import { diagnosisRequest } from '../src/components/diagnosis/api.js'
import { browserSession } from './helpers/session-storage.js'

test('Diagnosis uses the shared browser session and preserves request cancellation', async t => {
  const storage = browserSession(t)
  storage.setItem('snd_access_token', 'shared-token')
  const controller = new AbortController()
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/deployments/id/diagnoses')
    assert.equal(options.headers.Authorization, 'Bearer shared-token')
    assert.equal(options.credentials, 'omit')
    assert.equal(options.cache, 'no-store')
    assert.equal(options.signal, controller.signal)
    assert.deepEqual(JSON.parse(options.body), { with_rag: true })
    return { ok: true, status: 202, json: async () => ({ status: 'pending' }) }
  })
  const response = await diagnosisRequest('/deployments/id/diagnoses', {
    method: 'POST', body: { with_rag: true }, signal: controller.signal,
  })
  assert.equal(response.status, 'pending')
})

test('Diagnosis reads the current token on every request rather than retaining a second session', async t => {
  const storage = browserSession(t)
  const tokens = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    tokens.push(options.headers.Authorization)
    return { ok: true, status: 200, json: async () => [] }
  })
  storage.setItem('snd_access_token', 'first-login')
  await diagnosisRequest('/deployments')
  storage.setItem('snd_access_token', 'next-login')
  await diagnosisRequest('/deployments')
  assert.deepEqual(tokens, ['Bearer first-login', 'Bearer next-login'])
})

test('expired or missing sessions keep the safe Diagnosis error message', async t => {
  const storage = browserSession(t)
  storage.setItem('snd_access_token', 'expired-token')
  const tokens = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    tokens.push(options.headers.Authorization)
    return {
      ok: false, status: 401,
      json: async () => { throw new Error('Private error bodies must not be read') },
    }
  })
  await assert.rejects(diagnosisRequest('/diagnoses/id'), {
    message: 'Your session expired. Please sign in again.', status: 401,
  })
  storage.removeItem('snd_access_token')
  await assert.rejects(diagnosisRequest('/diagnoses/id'), /session expired/)
  assert.deepEqual(tokens, ['Bearer expired-token', undefined])
})

test('aborted Diagnosis requests retain AbortError', async t => {
  browserSession(t)
  const error = new DOMException('Request aborted', 'AbortError')
  t.mock.method(globalThis, 'fetch', async () => { throw error })
  await assert.rejects(diagnosisRequest('/deployments'), failure => failure === error)
})
