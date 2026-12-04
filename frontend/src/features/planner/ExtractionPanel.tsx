import { useRef, useState, type FormEvent } from 'react'
import { StatusPanel } from '../../components/StatusPanel'
import { ApiError, authenticatedRequest } from '../auth/session'
import type { TripDraft } from './tripDraft'

const fields = {
  destination: 'Destination', start_date: 'Start date', end_date: 'End date',
  duration_days: 'Duration', travelers: 'Number of travelers', budget: 'Budget', currency: 'Currency',
  interests: 'Interests', lodging: 'Lodging', transportation: 'Transportation',
} as const
type ExtractionField = keyof typeof fields
const entries = Object.entries(fields) as [ExtractionField, string][]

interface Suggestions {
  fields: Record<ExtractionField, string | number | null>
  ambiguous_fields: ExtractionField[]
}

function extractionError(error: unknown) {
  if (!(error instanceof ApiError)) return 'Could not connect to extraction. Your input is still here.'
  if (error.status === 429) return 'Extraction quota is currently exhausted. Try again later.'
  if (error.status === 504) return 'Extraction timed out. Try again or continue manually.'
  if (error.status === 401) return 'Your session expired. Sign in again.'
  if (error.status === 422) return 'Review the trip text, dates, budget, currency and travelers, or continue manually.'
  return 'Extraction is unavailable. Try again or continue manually.'
}

export function ExtractionPanel({ accountId, onApply }: {
  accountId: string
  onApply: (values: Partial<TripDraft>) => void
}) {
  const [text, setText] = useState('')
  const [suggestions, setSuggestions] = useState<Suggestions | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [applied, setApplied] = useState(false)
  const pending = useRef(false)
  const input = useRef<HTMLTextAreaElement>(null)
  const review = useRef<HTMLHeadingElement>(null)

  async function extract(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending.current || !text.trim()) return
    pending.current = true
    setBusy(true)
    setError('')
    setApplied(false)
    setSuggestions(null)
    try {
      const result = await authenticatedRequest<Suggestions>(accountId, '/ai/extract', {
        method: 'POST', body: JSON.stringify({ text }),
      })
      setSuggestions(result)
      requestAnimationFrame(() => review.current?.focus())
    } catch (failure) {
      setError(extractionError(failure))
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  const applicable: Partial<TripDraft> = {}
  if (suggestions) for (const [field] of entries) {
    const value = suggestions.fields[field]
    if (field !== 'duration_days' && value != null && !suggestions.ambiguous_fields.includes(field)) {
      applicable[field] = String(value)
    }
  }

  return (
    <section className="trip-card extraction-panel" aria-labelledby="extract-title">
      <h2 id="extract-title">Describe your trip</h2>
      <form className="form-field" onSubmit={extract} aria-busy={busy}>
        <label htmlFor="trip-request">Travel request</label>
        <p id="trip-request-example">Example: Trip to Kyoto for three days with two travelers and a budget of 950.10 USD.</p>
        <textarea id="trip-request" ref={input} value={text} rows={3} maxLength={2000} required disabled={busy}
          aria-describedby="trip-request-example" onChange={event => {
            setText(event.target.value)
            setSuggestions(null)
            setError('')
            setApplied(false)
          }} />
        <div className="button-row">
          <button type="submit" className="button button-primary" disabled={busy || !text.trim()}>Extract trip details</button>
        </div>
      </form>
      {busy && <StatusPanel variant="loading" title="Extracting trip details…" />}
      {error && <StatusPanel variant="error" title={error} />}
      {applied && <StatusPanel variant="success" title="Extracted details applied. Review the planner fields before continuing." />}
      {suggestions && (
        <section className="trip-stack" aria-labelledby="extract-review-title">
          <h3 id="extract-review-title" ref={review} tabIndex={-1}>Review extracted details</h3>
          <p>Applying fills only the specified fields shown below. Check the values before applying.</p>
          <dl className="trip-facts">
            {entries.map(([field, label]) => {
              const value = suggestions.fields[field]
              return <div key={field}><dt>{label}</dt><dd>{
                suggestions.ambiguous_fields.includes(field) ? 'Ambiguous · review manually'
                  : value == null ? 'Unspecified'
                    : field === 'duration_days' ? `${value} ${value === 1 ? 'day' : 'days'}` : value
              }</dd></div>
            })}
          </dl>
          {suggestions.fields.duration_days != null && (!suggestions.fields.start_date || !suggestions.fields.end_date) &&
            <p>Choose the travel dates manually in the planner.</p>}
          <div className="button-row">
            <button type="button" className="button button-primary" disabled={!Object.keys(applicable).length} onClick={() => {
              onApply(applicable)
              setSuggestions(null)
              setApplied(true)
              requestAnimationFrame(() => document.querySelector<HTMLElement>('.trip-form input')?.focus())
            }}>Apply extracted details</button>
            <button type="button" className="button button-outline" onClick={() => {
              setSuggestions(null)
              input.current?.focus()
            }}>Dismiss suggestions</button>
          </div>
        </section>
      )}
    </section>
  )
}
