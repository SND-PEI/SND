// Presentation only: use recorded results without inferring causes or QoS thresholds.
export function canDiagnoseDeployment(deployment) {
  return ['running', 'failed'].includes(deployment.status) && deployment.nodes.some(node =>
    node.state !== 'deleted' && Number.isInteger(node.vmid) && Boolean(node.address)
  )
}

export function evidenceSummary(evidence = []) {
  const states = { pass: 'passed', fail: 'failed', unavailable: 'unavailable', partial: 'partial coverage', not_run: 'not run', not_applicable: 'not applicable' }
  return evidence.filter(item => ['get_checks', 'iperf'].includes(item.tool)).map(item => {
    const result = item.result || {}
    const checks = item.tool === 'get_checks' && Array.isArray(item.output?.checks) ? item.output.checks : []
    const failed = checks.filter(check => check.passed === false)
    const count = checks.length ? ` (${checks.filter(check => check.passed === true).length} passed, ${failed.length} failed)` : ''
    const tested = checks.length ? ` Executed: ${[...new Set(checks.map(check => check.name))].join(', ')}.` : ''
    const names = failed.length ? ` Failures: ${[...new Set(failed.map(check => check.name))].join(', ')}.` : ''
    const name = item.tool === 'get_checks' ? 'Network checks' : `iPerf ${item.output?.protocol?.toUpperCase() || ''}`.trim()
    const metrics = (result.measurements || []).filter(metric => ['received_bitrate', 'loss'].includes(metric.name)).map(metric => metric.name === 'received_bitrate' ? `${(metric.value / 1e6).toFixed(2)} Mbps received` : `${metric.value}% loss`).join(', ')
    return `${name}${count}: ${states[result.status] || 'no result'}.${tested}${names}${metrics ? ` ${metrics}.` : ''}`
  }).join('\n')
}

// Keep the chat deliberately short; the Markdown report retains the complete original text.
export function compactDiagnosis(result) {
  const health = ['healthy', 'unhealthy'].includes(result.health) ? result.health : 'undetermined'
  if (health === 'healthy') return { health, detail: 'The executed checks passed.' }
  const causes = result.probable_causes?.length ? result.probable_causes : result.cause ? [result.cause] : []
  if (!causes.length) return { health, detail: health === 'unhealthy'
    ? 'The cause could not be confirmed.' : 'Not enough evidence to determine the network state.' }
  // Preserve every supported problem, including legacy records with several sentences.
  return { health, detail: causes.map(cause => cause.replace(/\s+/g, ' ').trim()).join('; ') }
}
