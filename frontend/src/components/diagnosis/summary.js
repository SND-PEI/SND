// Presentation only: use recorded results without inferring causes or QoS thresholds.
export function canDiagnoseDeployment(deployment) {
  return ['running', 'failed'].includes(deployment.status) && deployment.nodes.some(node =>
    node.state !== 'deleted' && Number.isInteger(node.vmid) && Boolean(node.address)
  )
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
