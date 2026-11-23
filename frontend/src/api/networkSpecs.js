import { apiRequest } from "./client";

export function getNetworkSpecVersion(specId, version) {
    return apiRequest(`/network-specs/${specId}/versions/${version}`)
}