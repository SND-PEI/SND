import { useEffect, useRef, useState } from 'react'
import {
  makeProposal,
  mockDeploymentResult,
  mockNetwork,
  mockProposal,
  mockRefinedProposals,
} from '../data/mock.js'
import { createId, loadJSON, saveJSON } from './storage.js'
import { createConversation, sendMessage } from '../api/conversations.js'

const STORAGE_KEY = 'snd.conversations'
const REPLY_DELAY_MS = 1200
const TITLE_MAX_LENGTH = 40

function makeTitle(text) {
  const firstLine = text.split('\n')[0].trim()
  return firstLine.length > TITLE_MAX_LENGTH
    ? `${firstLine.slice(0, TITLE_MAX_LENGTH).trimEnd()}…`
    : firstLine
}

export function useConversations() {
  const [conversations, setConversations] = useState(() => loadJSON(STORAGE_KEY, []))
  const [pending, setPending] = useState([])
  const timers = useRef(new Set())

  useEffect(() => {
    saveJSON(STORAGE_KEY, conversations)
  }, [conversations])

  useEffect(() => {
    const active = timers.current
    return () => active.forEach(clearTimeout)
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

  function send(conversationId, text) {
    const id = conversationId ?? createId()
    const messages = conversations.find((c) => c.id === conversationId)?.messages ?? []
    const lastProposal = messages.findLast((m) => m.proposal)
    // Refinement requests get a different canned proposal each time
    const proposal =
      lastProposal?.decision === 'refine'
        ? mockRefinedProposals[
            messages.filter((m) => m.proposal).length % mockRefinedProposals.length
          ]
        : mockProposal

    const userMessage = { id: createId(), role: 'user', text }

    if (conversationId) {
      addMessage(id, userMessage)
    } else {
      setConversations((cs) => [
        { id, title: makeTitle(text), messages: [userMessage], updatedAt: Date.now() },
        ...cs,
      ])
    }

    setPending((p) => [...p, id])
    const timer = setTimeout(() => {
      timers.current.delete(timer)
      addMessage(id, { id: createId(), role: 'assistant', proposal, decision: null })
      setPending((p) => p.filter((x) => x !== id))
    }, REPLY_DELAY_MS)
    timers.current.add(timer)

    return id
  }

  async function sendToBackend(conversationId, text) {
    let id = conversationId
    if (!id) {
      const conversation = await createConversation()
      id = conversation.id

      setConversations((cs) => [
        { id,
          source: 'backend',
          title: conversation.title || makeTitle(text),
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

      return {
        conversationId: id,
        jobId: result.job_id,
      }
    } catch (error) {
      error.conversationId = id
      throw error
    }
  }

  function addBackendMessages(conversationId, backendMessages) {
    if (!Array.isArray(backendMessages)) return

    setConversations((conversations) =>
      conversations.map((conversation) => {
        if (conversation.id !== conversationId) {
          return conversation
        }

        const existingIds = new Set(
          conversation.messages.map((message) => message.id)
        )

        const newMessages = backendMessages.filter((message) => {
          if (message.sender !== 'assistant' || typeof message.text !== 'string' || !message.id) return false

          if (existingIds.has(message.id)) return false

          existingIds.add(message.id)
          return true
        })
        .map((message) => ({
          id: message.id,
          role: 'assistant',
          text: message.text,
          specId: message.spec_id ?? null,
          specVersion: message.spec_version ?? null,
        }))

      if (newMessages.length === 0) {
        return conversation
      }

      return {
        ...conversation,
        messages: [...conversation.messages, ...newMessages],
        updatedAt: Date.now(),
      }
      })
    )
  }

  function decide(conversationId, messageId, decision) {
    updateConversation(conversationId, (c) => ({
      messages: c.messages.map((m) => (m.id === messageId ? { ...m, decision } : m)),
    }))
  }

  function refine(conversationId, proposalId, values) {
    decide(conversationId, proposalId, 'refined')
    addMessage(conversationId, {
      id: createId(),
      role: 'assistant',
      proposal: makeProposal(
        values,
        "I've applied your changes. Please review the updated configuration.",
      ),
      decision: null,
    })
  }

  function deploy(conversationId, proposalId) {
    decide(conversationId, proposalId, 'deploy')
    addMessage(conversationId, {
      id: createId(),
      role: 'assistant',
      deployment: {
        startedAt: Date.now(),
        result: mockDeploymentResult,
        network: mockNetwork,
        savedNetworkId: null,
      },
    })
  }

  function markSaved(conversationId, messageId, networkId) {
    updateConversation(conversationId, (c) => ({
      messages: c.messages.map((m) =>
        m.id === messageId ? { ...m, deployment: { ...m.deployment, savedNetworkId: networkId } } : m,
      ),
    }))
  }

  const sorted = [...conversations].sort((a, b) => b.updatedAt - a.updatedAt)

  return { conversations: sorted, pending, send, sendToBackend, addBackendMessages, decide, refine, deploy, markSaved }
}
