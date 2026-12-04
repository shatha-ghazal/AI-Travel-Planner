import { authenticatedRequest } from '../auth/session'
import { pageSize, type Page } from './adminApi'

export interface CostPeriod {
  utc_start: string
  estimated_usd: string | null
  priced_requests: number
  provider_requests: number
}

export interface AnalyticsReport {
  from_utc: string
  as_of_utc: string
  accounts: number
  active_accounts: number
  signups: number
  total_saved_trips: number
  saved_trips: number
  generated_itineraries: number
  sign_in_sessions: number
  monthly: { utc_start: string; signups: number; saved_trips: number; generated_itineraries: number }[]
  popular_destinations: { name: string; saved_trips: number }[]
  ai: {
    requests: number
    active_accounts: number
    outcomes: Record<string, number>
    operations: Record<string, number>
    tokens: Record<'input' | 'output' | 'total', { total: number | null; recorded: number }>
    daily_cost: CostPeriod[]
    monthly_cost: CostPeriod[]
  }
}

export interface ActivityEvent {
  id: string
  occurred_at: string
  kind: 'audit' | 'system' | 'ai'
  code: string
  component: string
  actor_id: string | null
  target_id: string | null
  http_status: number | null
}

export const emptyActivityFilters = { kind: '', code: '', since: '', before: '' }
export const eventCodes = {
  audit: ['account_activated', 'account_deactivated', 'destination_created', 'destination_updated', 'destination_deleted'],
  system: ['database_unavailable', 'service_failure', 'unhandled_error'],
  ai: ['timeout', 'connection', 'provider_quota', 'credentials', 'refused', 'empty', 'invalid_output',
    'truncated_output', 'request_rejected', 'sdk_error', 'provider_error', 'interrupted'],
}
export const activityKinds = { audit: 'Administrative audit', system: 'System error', ai: 'AI failure' }
export const readableCode = (value: string) => value.replaceAll('_', ' ')
const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 8 })

export function estimatedCostLabel(period: CostPeriod) {
  if (period.estimated_usd !== null) return usd.format(Number(period.estimated_usd))
  return period.provider_requests ? 'Estimate unavailable' : 'No live-provider requests'
}

export function utcEventTime(value: string) {
  return new Date(value).toISOString().slice(0, 19).replace('T', ' ') + ' UTC'
}

export function getAnalytics(accountId: string, months: number, signal: AbortSignal) {
  return authenticatedRequest<AnalyticsReport>(accountId, '/admin/analytics?months=' + months, { signal })
}

export function getActivity(accountId: string, offset: number, filters: typeof emptyActivityFilters, signal: AbortSignal, limit = pageSize) {
  const query = new URLSearchParams({ offset: String(offset), limit: String(limit) })
  for (const [key, value] of Object.entries(filters)) if (value) query.set(key, value)
  return authenticatedRequest<Page<ActivityEvent>>(accountId, '/admin/activity?' + query, { signal })
}
