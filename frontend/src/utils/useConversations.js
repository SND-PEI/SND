import { useCallback, useEffect, useState } from 'react'
import { createId } from './storage.js'
import { createConversation, getConversations, sendMessage } from '../api/conversations.js'

// Same rule as the backend, which saves the title from the first message.
const NEW_TITLE = 'New conversation'
const TITLE_MAX_LENGTH = 60

function makeTitle(text) {
  const firstLine = text.trim().split('\n')[0]
  return firstLine.length > TITLE_MAX_LENGTH
    ? `${firstLine.slice(0, TITLE_MAX_LENGTH).trimEnd()}…`
    : firstLine
}

export function useConversations() {
  const [conversations, setConversations] = useState([])
  const [conversationsLoading, setConversationsLoading] = useState(true)
  // NetworkSpec per assistant message id, kept here so a conversation opens instantly when you come back to it.
  // null = the spec failed to load (retried the next time the conversation opens).
  const [networkSpecs, setNetworkSpecs] = useState({})

  useEffect(() => {
    let active = true

    getConversations()
      .then((result) => {
        if (!active) return

        setConversations((current) => {
          const existing = new Map(current.map((c) => [c.id, c]))

          const loaded = result.map((c) => ({
            id: c.id,
            source: 'backend',
            title: c.title,
            messages: existing.get(c.id)?.messages ?? [],
            updatedAt:
              existing.get(c.id)?.updatedAt ??
              new Date(c.createdAt).getTime(),
          }))

          const loadedIds = new Set(loaded.map((c) => c.id))

          return [
            ...loaded,
            ...current.filter((c) => !loadedIds.has(c.id)),
          ]
        })
      })
      .catch((error) => {
        console.error('Failed to load conversations: ', error)
      })
      .finally(() => {
        if (active) setConversationsLoading(false)
      })

    return () => {
      active = false
    }
  }, [])

  function updateConversation(id, update) {
    setConversations((cs) => cs.map((c) => (c.id === id ? { ...c, ...update(c) } : c)))
  }

  function addMessage(conversationId, message) {
    updateConversation(conversationId, (c) => ({
      messages: [...c.messages, message],
      updatedAt: Date.now(),
    }))
  }

  async function sendToBackend(conversationId, text) {
    let id = conversationId
    if (!id) {
      const conversation = await createConversation()
      id = conversation.id

      setConversations((cs) => [
        { id,
          source: 'backend',
          title: conversation.title,
          messages: [],
          updatedAt: Date.now(),
        },
        ...cs,
      ])
    }

    try {
      const result = await sendMessage(id, text)

      addMessage(id, {
        id: createId(),
        role: 'user',
        text,
      })
      // Show the title the backend just saved, without reloading the list.
      updateConversation(id, (c) => (c.title === NEW_TITLE ? { title: makeTitle(text) } : {}))

      return {
        conversationId: id,
        jobId: result.job_id,
      }
    } catch (error) {
      error.conversationId = id
      throw error
    }
  }

  const addBackendMessages = useCallback((conversationId, backendMessages) => {
    if (!Array.isArray(backendMessages)) return

    const messages = backendMessages
      .filter(
        (message) =>
          message.id &&
          typeof message.text === 'string' &&
          ['user', 'assistant'].includes(message.sender)
      )
      .map((message) => ({
        id: message.id,
        role: message.sender,
        text: message.text,
        specId: message.spec_id ?? null,
        specVersion: message.spec_version ?? null,
      }))

      setConversations((current) =>
        current.map((conversation) =>
          conversation.id === conversationId
            ? { ...conversation, messages }
            : conversation
        )
      )
  }, [])

  const addNetworkSpecs = useCallback((entries) => {
    setNetworkSpecs((current) => ({ ...current, ...Object.fromEntries(entries) }))
  }, [])

  const sorted = [...conversations].sort((a, b) => b.updatedAt - a.updatedAt)

  return {
    conversations: sorted,
    conversationsLoading,
    sendToBackend,
    addBackendMessages,
    networkSpecs,
    addNetworkSpecs,
  }
}
