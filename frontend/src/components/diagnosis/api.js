import { apiRequest } from '../../api/client.js'

export async function diagnosisRequest(path, { signal, method = 'GET', body, responseType = 'json' } = {}) {
  try {
    return await apiRequest(path, {
      method, signal, body, responseType, credentials: 'omit', cache: 'no-store',
    })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    const messages = {
      401: 'Your session expired. Please sign in again.',
      404: 'Deployment or diagnosis not found.',
      409: 'Operation unavailable: check the deployment inventory, status and active diagnoses.',
      422: 'The submitted data is invalid.',
      503: 'The service is temporarily unavailable.',
    }
    const failure = new Error(messages[error.status] || 'Could not contact the diagnosis API.')
    failure.status = error.status
    throw failure
  }
}
