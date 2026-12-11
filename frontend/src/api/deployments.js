import { apiRequest } from './client'

export function createDeployment(specId, version) {
    return apiRequest('/deployments', {
        method: 'POST',
        body: {
            spec_id: specId,
            version,
        },
    })
}