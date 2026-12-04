import { currencies } from '../profile/profileApi'
import { decimalAmountPattern } from '../trips/budgetTypes'
import type { Itinerary, ItineraryDay, TripFields } from '../trips/tripApi'

export type TripDraft = Record<keyof TripFields, string>
export type DraftErrors = Partial<Record<keyof TripDraft, string>>

export const emptyDraft: TripDraft = {
  destination: '', start_date: '', end_date: '', travelers: '1', budget: '',
  currency: '', interests: '', lodging: '', transportation: '',
}

export function draftFromTrip(trip: TripFields): TripDraft {
  return {
    destination: trip.destination, start_date: trip.start_date, end_date: trip.end_date,
    travelers: String(trip.travelers), budget: trip.budget, currency: trip.currency,
    interests: trip.interests ?? '', lodging: trip.lodging ?? '', transportation: trip.transportation ?? '',
  }
}

const dayLength = 86_400_000
export const aiItineraryDurationMessage = 'AI itineraries support 1 to 30 inclusive days. Use manual planning for longer trips.'

export function exceedsAiDuration(trip: Pick<TripFields, 'start_date' | 'end_date'>) {
  return (calendarTimestamp(trip.end_date) - calendarTimestamp(trip.start_date)) / dayLength + 1 > 30
}

function calendarTimestamp(value: string) {
  if (!/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(value) || value.startsWith('0000')) return NaN
  const date = new Date(`${value}T00:00:00Z`)
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value ? date.getTime() : NaN
}

export function validateDraft(draft: TripDraft): DraftErrors {
  const errors: DraftErrors = {}
  const start = calendarTimestamp(draft.start_date)
  const end = calendarTimestamp(draft.end_date)
  if (!Number.isFinite(start)) errors.start_date = 'Enter a valid start date.'
  if (!Number.isFinite(end)) errors.end_date = 'Enter a valid end date.'
  else if (end < start) errors.end_date = 'End date must be on or after the start date.'
  else if ((end - start) / dayLength > 365) errors.end_date = 'Choose no more than 366 days, including both dates.'
  if (!/^[0-9]{1,3}$/.test(draft.travelers) || Number(draft.travelers) < 1 || Number(draft.travelers) > 100) {
    errors.travelers = 'Enter a whole number from 1 to 100.'
  }
  if (!decimalAmountPattern.test(draft.budget.trim())) {
    errors.budget = 'Enter a nonnegative amount with up to 10 whole digits and 2 decimal places.'
  }
  if (!currencies.includes(draft.currency)) errors.currency = 'Choose a supported currency.'

  const limits = { destination: 200, interests: 500, lodging: 200, transportation: 200 } as const
  for (const field of Object.keys(limits) as (keyof typeof limits)[]) {
    const value = draft[field].trim()
    if (field === 'destination' && !value) errors[field] = 'Enter a destination.'
    else if (/[\u0000\uD800-\uDFFF]/u.test(value)) errors[field] = 'Remove invalid characters.'
    else if (Array.from(value).length > limits[field]) errors[field] = `Use no more than ${limits[field]} characters.`
  }
  return errors
}

export function fieldsFromDraft(draft: TripDraft): TripFields {
  return {
    ...draft, destination: draft.destination.trim(), travelers: Number(draft.travelers),
    budget: draft.budget.trim(), interests: draft.interests.trim() || null,
    lodging: draft.lodging.trim() || null, transportation: draft.transportation.trim() || null,
  }
}

export function reviewDraft(draft: TripDraft, previous?: Itinerary): { fields: TripFields; itinerary: Itinerary; addedDays: boolean } {
  const fields = fieldsFromDraft(draft)
  const existingDays = new Map(previous?.days.map(day => [day.date, day]))
  const days: ItineraryDay[] = []
  let addedDays = false
  let retainedDays = false
  const end = calendarTimestamp(fields.end_date)
  for (let time = calendarTimestamp(fields.start_date); time <= end; time += dayLength) {
    const date = new Date(time).toISOString().slice(0, 10)
    const existing = existingDays.get(date)
    if (existing) {
      days.push(existing)
      retainedDays = true
    } else {
      addedDays = true
      days.push({
        date,
        morning: [{ title: 'Explore a local neighborhood', category: 'activity' }],
        afternoon: [{ title: 'Visit a museum or public garden', category: 'activity' }],
        evening: [{ title: 'Try a local dinner spot', category: 'dining' }],
      })
    }
  }
  const generation_source = retainedDays ? previous?.generation_source : undefined
  return { fields, itinerary: { version: 1, days, generation_source }, addedDays }
}
