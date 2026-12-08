export async function diagnosisRequest(path, token, { signal, method = 'GET', body } = {}) {
  const response = await fetch(`/api${path}`, {
    method, signal, credentials: 'omit', cache: 'no-store',
    headers: { Authorization: `Bearer ${token}`, ...(body ? { 'Content-Type': 'application/json' } : {}) },
    ...(body ? { body: JSON.stringify(body) } : {}),
  })
  if (!response.ok) {
    const messages = {
      401: 'A sessão expirou ou o token é inválido.', 404: 'Deployment ou diagnóstico não encontrado.',
      409: 'Operação indisponível: confirme o inventário do deployment, o seu estado e se já existe um diagnóstico ativo.',
      422: 'Os dados enviados não são válidos.', 503: 'O serviço está temporariamente indisponível.',
    }
    throw new Error(messages[response.status] || 'Não foi possível contactar a API de diagnóstico.')
  }
  return response.json()
}
