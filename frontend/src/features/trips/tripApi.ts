import { ApiError, authenticatedRequest } from '../auth/session'
import type { TravelPreferences } from '../profile/profileApi'
import type { Expenses, TripBudget } from './budgetTypes'

export interface AttractionPhoto {
  url: string
  source_url: string
  artist: string
  license: string
  license_url: string
}

export interface PhotoLookupResult {
  outcome?: string
  retryAfter?: number
  photo: AttractionPhoto | null
  website: string | null
}

export interface AttractionDetails {
  photo?: AttractionPhoto | null
  admission: {
    status: 'fixed' | 'free' | 'starting' | 'variable' | 'unknown'
    source_url?: string | null
    verified_on?: string | null
    category?: string | null
    conditions?: string | null
    original_amount?: string | null
    original_currency?: string | null
    usd_per_person?: string | null
    usd_group_total?: string | null
    group_travelers?: number | null
    budget_rate?: { currency: string } | null
    usd_rate?: { source: string; rate_date?: string | null; converted_on: string } | null
  }
}

export interface Activity {
  title: string
  category: 'attraction' | 'activity' | 'dining' | 'transport'
  description?: string | null
  attraction?: AttractionDetails | null
}

export interface ItineraryDay {
  date: string
  morning: Activity[]
  afternoon: Activity[]
  evening: Activity[]
  expenses?: Partial<Expenses>
}

export interface Itinerary {
  version: 1
  days: ItineraryDay[]
  generation_source?: 'fake' | 'gemini' | null
}

export interface TripFields extends TravelPreferences {
  destination: string
  start_date: string
  end_date: string
  travelers: number
  budget: string
  currency: string
}

export interface TripInput extends TripFields {
  itinerary: Itinerary
}

export interface TripSummary extends TripFields {
  id: string
  revision: number
  created_at: string
  updated_at: string
}

export interface TripDetail extends TripSummary {
  itinerary: Itinerary
  budget_summary: TripBudget
}

export interface ItineraryPreview {
  itinerary: Itinerary
  budget_summary: TripBudget
}

const tripPath = (id: string) => `/trips/${encodeURIComponent(id)}`

async function readTripPdf(response: Response) {
  if (response.headers.get('content-type')?.split(';', 1)[0].trim() !== 'application/pdf') {
    throw new ApiError(502)
  }
  const header = response.headers.get('content-disposition') ?? ''
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(header)?.[1]
  const fallback = /filename="([A-Za-z0-9_-]+\.pdf)"/i.exec(header)?.[1] ?? 'travel-itinerary.pdf'
  let filename = fallback
  if (encoded) {
    try {
      const decoded = decodeURIComponent(encoded)
      if (/^[\p{L}\p{N}\p{M}_-]+\.pdf$/u.test(decoded)) filename = decoded
    } catch {
      // Keep the safe fallback if the encoded filename is malformed.
    }
  }
  return { filename, blob: await response.blob() }
}

export const tripApi = {
  attractions: (accountId: string, input: TripInput, signal: AbortSignal) =>
    authenticatedRequest<ItineraryPreview>(accountId, '/trips/attraction-preview?include_photos=false', {
      method: 'POST', body: JSON.stringify(input), signal,
    }),
  photo: (accountId: string, destination: string, title: string, signal: AbortSignal, excludeUrl?: string) =>
    authenticatedRequest<PhotoLookupResult>(accountId, '/trips/attraction-photo', {
      method: 'POST', body: JSON.stringify({ destination, title, exclude_url: excludeUrl }), signal,
      headers: ['127.0.0.1', 'localhost', '[::1]'].includes(window.location.hostname)
        && window.sessionStorage.getItem('attraction-photo-diagnostics') === '1'
        ? { 'X-Photo-Diagnostics': '1' } : undefined,
    }, async response => {
      const result: PhotoLookupResult = await response.json()
      const outcome = response.headers.get('X-Photo-Outcome')
      const retryAfter = response.headers.get('Retry-After')
      if (outcome) result.outcome = outcome
      if (retryAfter && /^\d{1,10}$/.test(retryAfter)) result.retryAfter = Number(retryAfter)
      return result
    }),
  generate: (accountId: string, input: { trip: TripFields } | { trip_id: string; revision: number }) =>
    authenticatedRequest<ItineraryPreview>(accountId, '/ai/itineraries', {
      method: 'POST', body: JSON.stringify(input),
    }),
  list: (accountId: string, limit: number, offset: number) =>
    authenticatedRequest<TripSummary[]>(accountId, `/trips?limit=${limit}&offset=${offset}`),
  get: (accountId: string, id: string) => authenticatedRequest<TripDetail>(accountId, tripPath(id)),
  pdf: (accountId: string, id: string, signal: AbortSignal) =>
    authenticatedRequest(accountId, `${tripPath(id)}/pdf`, { signal }, readTripPdf),
  create: (accountId: string, input: TripInput) =>
    authenticatedRequest<TripDetail>(accountId, '/trips', { method: 'POST', body: JSON.stringify(input) }),
  update: (accountId: string, id: string, revision: number, input: TripInput) =>
    authenticatedRequest<TripDetail>(accountId, tripPath(id), {
      method: 'PUT', body: JSON.stringify({ ...input, revision }),
    }),
  remove: (accountId: string, id: string, revision: number) =>
    authenticatedRequest<void>(accountId, `${tripPath(id)}?revision=${revision}`, { method: 'DELETE' }),
}

export function tripError(error: unknown, operation: 'read' | 'save' | 'delete') {
  if (error instanceof ApiError) {
    if (error.status === 401) return 'Your session expired. Sign in again.'
    if (error.status === 404 || error.status === 403) return 'This trip is unavailable.'
    if (error.status === 422) return operation === 'save'
      ? 'The service rejected the trip. Review the form and itinerary before saving again.'
      : 'The requested trip or page is invalid.'
    return 'The trip service returned an error. Try again.'
  }
  if (operation === 'save') return 'Saving could not be confirmed. Check My trips before trying again.'
  if (operation === 'delete') return 'Deletion could not be confirmed. Reload the trip to check its status.'
  return 'Could not connect to the trip service. Check your connection and try again.'
}
