// Presentation only: use recorded results without inferring causes or QoS thresholds.
export function evidenceSummary(evidence = []) {
  const states = { pass: 'passou', fail: 'falhou', unavailable: 'indisponível', partial: 'cobertura parcial', not_run: 'não executado', not_applicable: 'não aplicável' }
  return evidence.filter(item => ['get_checks', 'iperf'].includes(item.tool)).map(item => {
    const result = item.result || {}
    const checks = item.tool === 'get_checks' && Array.isArray(item.output?.checks) ? item.output.checks : []
    const failed = checks.filter(check => check.passed === false)
    const count = checks.length ? ` (${checks.filter(check => check.passed === true).length} positivos, ${failed.length} negativos)` : ''
    const tested = checks.length ? ` Verificados: ${[...new Set(checks.map(check => check.name))].join(', ')}.` : ''
    const names = failed.length ? ` Falhas: ${[...new Set(failed.map(check => check.name))].join(', ')}.` : ''
    const name = item.tool === 'get_checks' ? 'Checks da rede' : `iPerf ${item.output?.protocol?.toUpperCase() || ''}`.trim()
    const metrics = (result.measurements || []).filter(metric => ['received_bitrate', 'loss'].includes(metric.name)).map(metric => metric.name === 'received_bitrate' ? `${(metric.value / 1e6).toFixed(2)} Mbps recebidos` : `${metric.value}% de perda`).join(', ')
    return `${name}${count}: ${states[result.status] || 'sem resultado'}.${tested}${names}${metrics ? ` ${metrics}.` : ''}`
  }).join('\n')
}
