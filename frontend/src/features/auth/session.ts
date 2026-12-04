import { useSyncExternalStore } from 'react'

export interface Account {
  id: string
  email: string
  role: 'user' | 'admin'
}

interface Credentials {
  email: string
  password: string
}

interface Session {
  access_token: string
  user: Account
}

type AuthState =
  | { status: 'loading' }
  | { status: 'guest'; message?: string; retryLogout?: boolean }
  | { status: 'error'; message: string }
  | { status: 'signed-in'; account: Account }

export class ApiError extends Error {
  constructor(readonly status: number, readonly retryAfter: string | null = null, readonly code?: string) {
    super('API request failed')
  }
}

type ReadResponse<T> = (response: Response) => Promise<T>

async function api<T>(path: string, init: RequestInit = {}, accessToken?: string, read?: ReadResponse<T>): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body) headers.set('Content-Type', 'application/json')
  if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`)
  const response = await fetch(`/api/v1${path}`, { ...init, headers, credentials: 'same-origin' })
  if (!response.ok) {
    const problem = path === '/ai/itineraries' && response.status === 422
      ? await response.json().catch(() => null) : null
    const code = typeof problem?.detail?.code === 'string' ? problem.detail.code : undefined
    throw new ApiError(response.status, response.headers.get('Retry-After'), code)
  }
  if (read) return read(response)
  if (response.status !== 204) return response.json() as Promise<T>
  return undefined as T
}

let state: AuthState = { status: 'loading' }
let session: Session | null = null
let pendingRefresh: Promise<Session | null> | null = null
let revision = 0
let channel: BroadcastChannel | undefined
const listeners = new Set<() => void>()

function publish(next: AuthState) {
  state = next
  listeners.forEach(listener => listener())
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function useAuth() {
  return useSyncExternalStore(subscribe, () => state)
}

function accept(next: Session) {
  session = next
  publish({ status: 'signed-in', account: next.user })
}

function clear(next: AuthState) {
  revision += 1
  session = null
  publish(next)
}

async function withCookieLock<T>(action: () => Promise<T>): Promise<T> {
  if (!navigator.locks || !channel) throw new ApiError(0)
  return await navigator.locks.request('ai-travel-planner:session', action)
}

function refresh(): Promise<Session | null> {
  if (pendingRefresh) return pendingRefresh
  const startedAt = revision
  const wasSignedIn = session !== null
  pendingRefresh = withCookieLock(async () => {
    if (startedAt !== revision) return null
    try {
      const next = await api<Session>('/auth/refresh', { method: 'POST' })
      if (startedAt !== revision) return null
      accept(next)
      return next
    } catch (error) {
      if (startedAt !== revision) return null
      if (!(error instanceof ApiError) || error.status !== 401) throw error
      clear({ status: 'guest', message: wasSignedIn ? 'Your session expired. Sign in again.' : undefined })
      return null
    }
  }).finally(() => { pendingRefresh = null })
  return pendingRefresh
}

export async function restoreSession() {
  if (state.status === 'error') publish({ status: 'loading' })
  const startedAt = revision
  try {
    await refresh()
  } catch (error) {
    if (startedAt === revision) clear({ status: 'error', message: authMessage(error, 'restore') })
  }
}

export function initializeSession() {
  if (channel) return
  if (typeof BroadcastChannel === 'function' && navigator.locks) {
    channel = new BroadcastChannel('ai-travel-planner:session')
    channel.onmessage = async (event) => {
      if (event.data !== 'changed') return
      clear({ status: 'loading' })
      const changedAt = revision
      await pendingRefresh?.catch(() => undefined)
      if (changedAt === revision) await restoreSession()
    }
  }
  void restoreSession()
}

export function registerAccount(credentials: Credentials) {
  return api<Account>('/auth/register', { method: 'POST', body: JSON.stringify(credentials) })
}

export function signIn(credentials: Credentials) {
  return withCookieLock(async () => {
    const next = await api<Session>('/auth/login', { method: 'POST', body: JSON.stringify(credentials) })
    revision += 1
    accept(next)
    channel?.postMessage('changed')
  })
}

export async function signOut() {
  clear({ status: 'guest' })
  try {
    await withCookieLock(async () => {
      await api<void>('/auth/logout', { method: 'POST' })
      clear({ status: 'guest' })
      channel?.postMessage('changed')
    })
  } catch {
    clear({ status: 'guest', message: 'Sign-out could not reach the server. Retry to end your session.', retryLogout: true })
  }
}

export async function authenticatedRequest<T>(accountId: string, path: string, init?: RequestInit, read?: ReadResponse<T>): Promise<T> {
  const initial = session
  if (initial?.user.id !== accountId) throw new ApiError(401)
  const startedAt = revision
  let result: T
  try {
    result = await api<T>(path, init, initial.access_token, read)
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 401 || startedAt !== revision) throw error
    const next = session !== initial ? session : await refresh()
    if (next?.user.id !== accountId || startedAt !== revision) throw error
    try {
      result = await api<T>(path, init, next.access_token, read)
    } catch (retryError) {
      if (retryError instanceof ApiError && retryError.status === 401 && session === next) clear({ status: 'guest', message: 'Your session expired. Sign in again.' })
      throw retryError
    }
  }
  if (startedAt !== revision || session?.user.id !== accountId) throw new ApiError(401)
  return result
}

export async function checkAccount(accountId: string) {
  const checkedAt = revision
  const account = await authenticatedRequest<Account>(accountId, '/auth/session')
  if (checkedAt !== revision || session?.user.id !== account.id) throw new ApiError(401)
  if (session.user.role !== account.role) accept({ ...session, user: account })
  return account
}

export function authMessage(error: unknown, action: 'register' | 'login' | 'restore' | 'profile'): string {
  if (error instanceof ApiError) {
    if (error.status === 0) return 'Use a browser with Web Locks and BroadcastChannel on HTTPS or the local app address.'
    if (error.status === 401) return action === 'login' ? 'The email or password is incorrect, or the account is inactive.' : 'Your session expired. Sign in again.'
    if (error.status === 409) return 'An account with that email already exists. Sign in instead.'
    if (error.status === 429) return error.retryAfter ? `Too many attempts. Try again in ${error.retryAfter} seconds.` : 'Too many attempts. Try again later.'
    if (error.status === 422) return action === 'profile' ? 'Review the profile fields and try again.' : 'Check the email and password requirements.'
    if (error.status === 403) return 'The server rejected this request. Open the app at its configured address.'
  }
  return 'The app could not reach the service. Check your connection and try again.'
}
