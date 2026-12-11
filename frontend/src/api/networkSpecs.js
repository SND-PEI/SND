import { apiRequest } from "./client";

export function getNetworkSpecVersion(specId, version) {
    return apiRequest(`/network-specs/${specId}/versions/${version}`)
}

export function createConfigGeneration(specId, version) {
    return apiRequest(`/network-specs/${specId}/config-generations`, {
        method: 'POST',
        body: { version },
    })
}

export function approveNetworkSpec(specId, version) {
    return apiRequest(`/network-specs/${specId}/versions/${version}/approve`, {
        method: 'POST',
    })
}