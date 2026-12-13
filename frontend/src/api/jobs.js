import { apiRequest } from './client'

export function getJob(jobId) {
    return apiRequest(`/jobs/${jobId}`)
}

export function getJobSteps(jobId) {
    return apiRequest(`/jobs/${jobId}/steps`)
}

export function retryJob(jobId) {
    return apiRequest(`/jobs/${jobId}/retry`, { method: 'POST' })
}
