import test from 'node:test'
import assert from 'node:assert/strict'
import { evidenceSummary } from '../src/components/diagnosis/summary.js'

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
