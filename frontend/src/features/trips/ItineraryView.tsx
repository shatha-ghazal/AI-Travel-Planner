import { useEffect, useId, useRef, useState } from 'react'
import { AttractionCard } from './AttractionCard'
import type { Activity, Itinerary, TripFields } from './tripApi'

const periods = ['morning', 'afternoon', 'evening'] as const
const categories: { value: Activity['category']; label: string }[] = [
  { value: 'attraction', label: 'Attraction' },
  { value: 'activity', label: 'Activity' },
  { value: 'dining', label: 'Dining' },
  { value: 'transport', label: 'Transport' },
]
const maxActivities = 8

export function TripFacts({ trip }: { trip: TripFields }) {
  return (
    <dl className="trip-facts">
      <div><dt>Dates</dt><dd>{trip.start_date} to {trip.end_date}</dd></div>
      <div><dt>Travelers</dt><dd>{trip.travelers}</dd></div>
      <div><dt>Budget</dt><dd>{trip.currency} {trip.budget}</dd></div>
      <div><dt>Interests</dt><dd>{trip.interests || 'No preference'}</dd></div>
      <div><dt>Lodging</dt><dd>{trip.lodging || 'No preference'}</dd></div>
      <div><dt>Transportation</dt><dd>{trip.transportation || 'No preference'}</dd></div>
    </dl>
  )
}

export function ItineraryView({ itinerary, enrichedItinerary, admissionPending, travelers = 1, onChange, disabled, accountId, destination }: {
  itinerary: Itinerary
  enrichedItinerary?: Itinerary
  admissionPending?: boolean
  travelers?: number
  onChange?: (itinerary: Itinerary) => void
  disabled?: boolean
  accountId?: string
  destination?: string
}) {
  const editorId = useId()
  const [editingTitle, setEditingTitle] = useState<string>()
  const focusTarget = useRef<string | undefined>(undefined)
  useEffect(() => {
    if (!focusTarget.current) return
    const target = document.getElementById(focusTarget.current)
    focusTarget.current = undefined
    const editor = target?.closest('details')
    if (editor) editor.open = true
    target?.focus()
  })

  function changePeriod(dayIndex: number, period: typeof periods[number], activities: Activity[]) {
    onChange?.({ ...itinerary, days: itinerary.days.map((day, index) =>
      index === dayIndex ? { ...day, [period]: activities } : day) })
  }

  return (
    <>
    {itinerary.generation_source && <p className="trip-card">
      {itinerary.generation_source === 'fake' ? 'Offline AI demonstration with synthetic suggestions.' : 'Includes AI-generated suggestions from Gemini.'}
      {' '}Prices are estimates. Independently verify prices, availability, opening hours, and travel suggestions.
    </p>}
    {(enrichedItinerary ?? itinerary).days.some(day => periods.some(period => day[period].some(activity => activity.attraction))) &&
      <p>Fixed verified admissions with a matching exchange rate set a minimum for daily activity estimates.</p>}
    <ol className="itinerary-days">
      {itinerary.days.map((day, dayIndex) => (
        <li key={day.date} className="trip-card">
          <h3><time dateTime={day.date}>{day.date}</time></h3>
          <div className="itinerary-periods">
            {periods.map(period => {
              const activities = day[period]
              const periodId = `${editorId}-${day.date}-${period}`
              const periodLabel = period[0].toUpperCase() + period.slice(1)
              return (
                <div key={period}>
                  <h4>{periodLabel}</h4>
                  {activities.length ? (
                    <ul>
                      {activities.map((activity, index) => (
                        <li key={index}>
                          {activity.category === 'attraction' ? <AttractionCard activity={enrichedItinerary ? {
                            ...activity, attraction: enrichedItinerary.days[dayIndex]?.[period][index]?.attraction,
                          } : activity} travelers={travelers} accountId={accountId} destination={destination}
                            admissionPending={admissionPending} photoPaused={editingTitle === `${periodId}-${index}`} /> : <>
                            {activity.title} <small>({activity.category})</small>
                            {activity.description && <p>{activity.description}</p>}
                          </>}
                          {onChange && <details className="activity-editor" name={editorId}>
                            <summary>Edit activity {index + 1}</summary>
                            <div className="activity-fields">
                              <label className="form-field">
                                Activity title
                                <input id={`${periodId}-${index}-title`} type="text" value={activity.title}
                                  disabled={disabled} required maxLength={200}
                                    onFocus={() => setEditingTitle(`${periodId}-${index}`)}
                                    onBlur={() => setEditingTitle(undefined)} onChange={event => {
                                    const title = event.currentTarget.value
                                    changePeriod(dayIndex, period, activities.map((entry, i) =>
                                      i === index ? { ...entry, title, attraction: undefined } : entry))
                                  }} />
                              </label>
                              <label className="form-field">
                                Category
                                <select value={activity.category} disabled={disabled} onChange={event => {
                                  const category = event.currentTarget.value as Activity['category']
                                  changePeriod(dayIndex, period, activities.map((entry, i) =>
                                    i === index ? { ...entry, category, attraction: undefined } : entry))
                                }}>
                                  {categories.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
                                </select>
                              </label>
                              <label className="form-field">
                                Activity description
                                <textarea rows={2} maxLength={500} value={activity.description ?? ''} disabled={disabled}
                                  onChange={event => {
                                    const description = event.currentTarget.value
                                    changePeriod(dayIndex, period, activities.map((entry, i) =>
                                      i === index ? { ...entry, description } : entry))
                                  }} />
                              </label>
                              <button type="button" className="button button-outline" disabled={disabled}
                                onClick={event => {
                                  const editor = event.currentTarget.closest('details')
                                  if (editor) editor.open = false
                                  focusTarget.current = `${periodId}-add`
                                  changePeriod(dayIndex, period, activities.filter((_, i) => i !== index))
                                }}>Remove activity</button>
                            </div>
                          </details>}
                        </li>
                      ))}
                    </ul>
                  ) : <p>No activities scheduled.</p>}
                  {onChange && <button id={`${periodId}-add`} type="button" className="button button-outline activity-add"
                    aria-label={`Add activity, ${period} on ${day.date}`}
                    disabled={disabled || activities.length >= maxActivities} onClick={() => {
                      focusTarget.current = `${periodId}-${activities.length}-title`
                      changePeriod(dayIndex, period, [...activities, { title: '', category: 'activity' }])
                    }}>Add activity</button>}
                  {onChange && activities.length >= maxActivities && <p>Maximum of eight activities per period.</p>}
                </div>
              )
            })}
          </div>
        </li>
      ))}
    </ol>
    </>
  )
}
