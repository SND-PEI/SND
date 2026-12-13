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

export function listDeployments() {
    return apiRequest('/deployments')
}

export function getDeployment(deploymentId) {
    return apiRequest(`/deployments/${deploymentId}`)
}

export function getDeploymentChecks(deploymentId) {
    return apiRequest(`/deployments/${deploymentId}/checks`)
}

export function stopDeployment(deploymentId) {
  return apiRequest(`/deployments/${deploymentId}/stop`, {
    method: 'POST',
  })
}