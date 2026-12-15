import { apiRequest } from './client.js'

export function loginUser(email, password) {
    return apiRequest('/auth/login', {
        method: 'POST',
        body: { email, password },
    })
}

export function registerUser(email, password) {
    return apiRequest('/auth/register', {
        method: 'POST',
        body: { email, password },
    })
}

export function logoutUser() {
    return apiRequest('/auth/logout', {
        method: 'POST',
    })
}