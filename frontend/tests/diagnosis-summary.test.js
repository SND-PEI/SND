import test from 'node:test'
import assert from 'node:assert/strict'
import { canDiagnoseDeployment, compactDiagnosis, evidenceSummary } from '../src/components/diagnosis/summary.js'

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

test('summarizes checks and measured traffic without inventing success for missing probes', () => {
  const text = evidenceSummary([
    { tool: 'get_checks', output: { checks: [{ name: 'ue_registered', passed: false }] }, result: { status: 'fail' } },
    { tool: 'iperf', output: { protocol: 'tcp' }, result: { status: 'unavailable' } },
    { tool: 'iperf', output: { protocol: 'udp' }, result: { status: 'pass', measurements: [{ name: 'received_bitrate', value: 1000000 }, { name: 'loss', value: 0 }] } },
  ])
  assert.match(text, /0 passed, 1 failed/)
  assert.match(text, /Failures: ue_registered/)
  assert.match(text, /iPerf TCP: unavailable/)
  assert.match(text, /1.00 Mbps received, 0% loss/)
  assert.equal(evidenceSummary([]), '')
})
