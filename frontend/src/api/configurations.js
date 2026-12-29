import { apiRequest } from "./client"

export function downloadConfigGeneration(generationId) {
    return apiRequest(`/config-generations/${generationId}/download`, {
        responseType: 'blob'
    })
}
