import { apiRequest } from './client'

export function listSavedNetworks() {
    return apiRequest('/saved-networks')
}

export function saveNetwork(name, specId, version) {
    return apiRequest('/saved-networks', {
        method: 'POST',
        body: { name, spec_id: specId, version },
    })
}

export function deleteSavedNetwork(networkId) {
    return apiRequest(`/saved-networks/${networkId}`, { method: 'DELETE' })
}
