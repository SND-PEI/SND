import { apiRequest } from './client'

export function createConversation() {
    return apiRequest('/conversations', {
        method: 'POST',
    })
}

export function getConversations() {
    return apiRequest('/conversations')
}

export function getConversation(conversationId) {
    return apiRequest(`/conversations/${conversationId}/`)
}

export function sendMessage(conversationId, text) {
    return apiRequest(`/conversations/${conversationId}/messages`, {
        method: 'POST',
        body: { text },
    })
}

export function getMessages(conversationId) {
    return apiRequest(`/conversations/${conversationId}/messages`)
}