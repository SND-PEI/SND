export async function diagnosisRequest(path, token, { signal, method = 'GET', body } = {}) {
  const response = await fetch(`/api${path}`, {
    method, signal, credentials: 'omit', cache: 'no-store',
    headers: { Authorization: `Bearer ${token}`, ...(body ? { 'Content-Type': 'application/json' } : {}) },
    ...(body ? { body: JSON.stringify(body) } : {}),
  })
  if (!response.ok) {
    const messages = {
      401: 'Your session expired. Please sign in again.',
      404: 'Deployment or diagnosis not found.',
      409: 'Operation unavailable: check the deployment inventory, status and active diagnoses.',
      422: 'The submitted data is invalid.',
      503: 'The service is temporarily unavailable.',
    }
    throw new Error(messages[response.status] || 'Could not contact the diagnosis API.')
  }
  return response.json()
}
