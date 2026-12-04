import { ApiError, authenticatedRequest } from '../auth/session'
import type { TripDetail } from '../trips/tripApi'

export interface ThreadSummary {
  id: string
  title: string
  trip_id: string | null
  message_count: number
}

export interface Message {
  position: number
  role: 'user' | 'assistant'
  content: string
  proposal: { trip_id: string; revision: number; change: { date: string } } | null
}

export interface Thread extends ThreadSummary {
  messages: Message[]
}

const path = '/assistant/threads'
const detailPath = (id: string) => `${path}/${encodeURIComponent(id)}`

export const assistantApi = {
  list: (account: string, offset = 0) =>
    authenticatedRequest<ThreadSummary[]>(account, `${path}?offset=${offset}`),
  get: (account: string, id: string, before?: number) =>
    authenticatedRequest<Thread>(account, detailPath(id) + (before ? `?before=${before}` : '')),
  create: (account: string, title: string, tripId: string) =>
    authenticatedRequest<Thread>(account, path, {
      method: 'POST', body: JSON.stringify({ title, trip_id: tripId || null }),
    }),
  send: (account: string, id: string, text: string) =>
    authenticatedRequest<Thread>(account, `${detailPath(id)}/messages`, {
      method: 'POST', body: JSON.stringify({ text }),
    }),
  remove: (account: string, id: string) =>
    authenticatedRequest<void>(account, detailPath(id), { method: 'DELETE' }),
  proposal: (account: string, id: string, position: number) =>
    authenticatedRequest<TripDetail>(account, `${detailPath(id)}/messages/${position}/proposal`),
}

export function assistantError(error: unknown) {
  if (!(error instanceof ApiError)) return 'Could not reach the assistant. Check your connection and try again.'
  switch (error.status) {
    case 401: return 'Your session expired. Sign in again.'
    case 404: return 'This conversation, trip, or proposal is unavailable.'
    case 409: return 'The conversation or trip changed. Reload the conversation and ask for a new proposal if needed.'
    case 413:
    case 422: return 'The assistant could not use this request. Try a shorter or clearer question.'
    case 429: return 'The daily AI allowance or provider capacity has been reached. Try again later.'
    case 504: return 'The assistant timed out. Your draft is still here.'
    default: return 'The assistant could not provide an answer. Try again.'
  }
}
