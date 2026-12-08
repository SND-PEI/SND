import test from 'node:test'
import assert from 'node:assert/strict'
import { diagnosisRequest } from '../src/components/diagnosis/api.js'

test('sends authenticated request to same-origin API without cookies', async () => {
  const original=globalThis.fetch
  globalThis.fetch=async (url,options) => {
    assert.equal(url,'/api/deployments/id/diagnoses')
    assert.equal(options.headers.Authorization,'Bearer test-token')
    assert.equal(options.credentials,'omit')
    assert.deepEqual(JSON.parse(options.body),{include_peer_checks:true})
    return {ok:true,json:async()=>({status:'pending'})}
  }
  try { assert.equal((await diagnosisRequest('/deployments/id/diagnoses','test-token',{method:'POST',body:{include_peer_checks:true}})).status,'pending') }
  finally { globalThis.fetch=original }
})

test('does not expose raw API error bodies or credentials', async () => {
  const original=globalThis.fetch
  globalThis.fetch=async()=>({ok:false,status:401,json:async()=>({detail:'private server information'})})
  try { await assert.rejects(diagnosisRequest('/diagnoses/id','test-token'), /token é inválido/) }
  finally { globalThis.fetch=original }
})
