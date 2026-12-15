import test from 'node:test'
import assert from 'node:assert/strict'
import { canDiagnoseDeployment, compactDiagnosis } from '../src/components/diagnosis/summary.js'

test('chat stays concise and never promotes unknown health to healthy', () => {
  assert.deepEqual(compactDiagnosis({ health: 'healthy', summary: 'long report', cause: 'ignored' }),
    { health: 'healthy', detail: 'The executed checks passed.' })
  assert.equal(compactDiagnosis({ health: 'unknown' }).health, 'undetermined')
  assert.equal(compactDiagnosis({ health: 'unhealthy', cause: 'AMF stopped. SMF stopped.' }).detail, 'AMF stopped. SMF stopped.')
  assert.equal(compactDiagnosis({ health: 'unhealthy', cause: 'Detailed cause', probable_causes: ['AMF is stopped', 'SMF is stopped'] }).detail, 'AMF is stopped; SMF is stopped')
})

test('Diagnostic is available only after deployment with a usable runtime VM', () => {
  const node = { vmid: 130, address: '10.0.0.5', state: 'running' }
  for (const status of ['running', 'failed']) {
    assert.equal(canDiagnoseDeployment({ status, nodes: [node] }), true)
  }
  for (const status of ['pending', 'deploying', 'stopping', 'stopped']) {
    assert.equal(canDiagnoseDeployment({ status, nodes: [node] }), false)
  }
  for (const nodes of [[], [{ ...node, state: 'deleted' }], [{ ...node, vmid: null }], [{ ...node, address: null }]]) {
    assert.equal(canDiagnoseDeployment({ status: 'failed', nodes }), false)
  }
})
