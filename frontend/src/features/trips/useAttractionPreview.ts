import { useEffect, useState } from 'react'
import { tripApi, type ItineraryPreview, type TripInput } from './tripApi'

export function useAttractionPreview(accountId: string, input: TripInput | null, includeWithoutAttractions = false) {
  const hasAttraction = input?.itinerary.days.some(day =>
    [day.morning, day.afternoon, day.evening].some(period => period.some(activity => activity.category === 'attraction')))
  const key = input && (hasAttraction || includeWithoutAttractions) ? JSON.stringify(input) : ''
  const [result, setResult] = useState<{ accountId: string; key: string; preview?: ItineraryPreview }>()
  useEffect(() => {
    if (!key) return
    let current = true
    const controller = new AbortController()
    const delay = window.setTimeout(() => {
      void tripApi.attractions(accountId, JSON.parse(key) as TripInput, controller.signal).then(preview => {
        if (current) setResult({ accountId, key, preview })
      }, () => {
        if (current) setResult({ accountId, key })
      })
    }, 350)
    return () => {
      current = false
      controller.abort()
      window.clearTimeout(delay)
    }
  }, [accountId, key])
  const current = result?.accountId === accountId && result.key === key
  return { preview: current ? result.preview : undefined, pending: Boolean(key) && !current }
}
