const API_BASE_URL = '/api'

export async function apiRequest(path, options = {}) {
    const {
        method = 'GET',
        body,
        headers = {},
        responseType = 'json',
        ...rest
    } = options

    const token = sessionStorage.getItem('snd_access_token')

    const response = await fetch(`${API_BASE_URL}${path}`, {
        ...rest,
        method,
        headers: {
            ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
            ...(token ? { Authorization: `Bearer ${token}` } : {}),
            ...headers,
        },
        ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
    })

    if (!response.ok) {
        const error = new Error(`API request failed: ${response.status}`)
        error.status = response.status
        throw error
    }

    if (response.status === 204) {
        return null
    }

    if (responseType === 'blob') {
        return response.blob()
    }

    return response.json()
}