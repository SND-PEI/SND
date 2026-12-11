import { useSyncExternalStore } from 'react'
import { getSession, subscribeSession } from './session.js'

export function useSession() {
  return useSyncExternalStore(subscribeSession, getSession)
}
