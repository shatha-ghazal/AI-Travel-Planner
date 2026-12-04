import { authenticatedRequest } from '../auth/session'

export interface TravelPreferences {
  interests: string | null
  currency: string | null
  lodging: string | null
  transportation: string | null
}

export interface Profile extends TravelPreferences {
  name: string | null
}

export const currencies = 'AED AUD CAD CHF CNY EUR GBP INR JPY NZD SAR SGD USD'.split(' ')

export function getProfile(accountId: string) {
  return authenticatedRequest<Profile>(accountId, '/profile')
}
