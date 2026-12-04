import { ApiError, authenticatedRequest } from '../auth/session'

export interface DestinationFields {
  name: string
  recommendation: string
}

export interface Destination extends DestinationFields {
  id: string
}

export interface ManagedAccount {
  id: string
  email: string
  name: string | null
  role: 'user' | 'admin'
  is_active: boolean
}

export interface Page<T> {
  items: T[]
  has_more: boolean
}

export const pageSize = 20
export const emptyFilters = { q: '', role: '', is_active: '' }

export function listUsers(accountId: string, offset: number, filters: typeof emptyFilters, signal: AbortSignal) {
  const query = new URLSearchParams({ offset: String(offset), limit: String(pageSize) })
  for (const [key, value] of Object.entries(filters)) if (value) query.set(key, value)
  return authenticatedRequest<Page<ManagedAccount>>(accountId, '/admin/users?' + query, { signal })
}

export function listDestinations(accountId: string, offset: number, admin: boolean, signal: AbortSignal) {
  const route = admin ? '/admin/destinations' : '/destinations'
  return authenticatedRequest<Page<Destination>>(accountId, route + '?offset=' + offset + '&limit=' + pageSize, { signal })
}

export function setAccountStatus(accountId: string, userId: string, active: boolean) {
  return authenticatedRequest<ManagedAccount>(accountId, '/admin/users/' + userId + '/status', {
    method: 'PATCH', body: JSON.stringify({ is_active: active }),
  })
}

export function saveDestination(accountId: string, id: string | null, fields: DestinationFields) {
  return authenticatedRequest<Destination>(accountId, '/admin/destinations' + (id ? '/' + id : ''), {
    method: id ? 'PUT' : 'POST', body: JSON.stringify(fields),
  })
}

export function deleteDestination(accountId: string, id: string) {
  return authenticatedRequest<void>(accountId, '/admin/destinations/' + id, { method: 'DELETE' })
}

export function adminError(error: unknown, fallback: string) {
  if (!(error instanceof ApiError)) return fallback
  if (error.status === 401) return 'Your session expired. Sign in again.'
  if (error.status === 403) return 'Administrator access is required.'
  if (error.status === 404) return 'This record is unavailable. Reload the list.'
  if (error.status === 422) return 'Check the form fields and try again.'
  return fallback
}
