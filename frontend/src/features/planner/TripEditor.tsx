import { useEffect, useRef, useState, type FormEvent } from 'react'
import { StatusPanel } from '../../components/StatusPanel'
import { BudgetSummary } from '../trips/BudgetSummary'
import type { TripBudget } from '../trips/budgetTypes'
import { ApiError } from '../auth/session'
import { currencies, type TravelPreferences } from '../profile/profileApi'
import { ItineraryView, TripFacts } from '../trips/ItineraryView'
import { DailyExpenseEditor, type ExpenseDraft } from '../trips/DailyExpenseEditor'
import { decimalAmountPattern, expenseCategories } from '../trips/budgetTypes'
import { tripApi, tripError, type Itinerary, type TripInput } from '../trips/tripApi'
import { useAttractionPreview } from '../trips/useAttractionPreview'
import { aiItineraryDurationMessage, exceedsAiDuration, fieldsFromDraft, reviewDraft, validateDraft, type DraftErrors, type TripDraft } from './tripDraft'

type Field = keyof TripDraft
const preferenceFields = ['currency', 'interests', 'lodging', 'transportation'] as const
const fields: { name: Field; label: string; type?: string; max?: number; optional?: boolean; inputMode?: 'numeric' | 'decimal' }[] = [
  { name: 'destination', label: 'Destination', max: 200 },
  { name: 'start_date', label: 'Start date', type: 'date' },
  { name: 'end_date', label: 'End date', type: 'date' },
  { name: 'travelers', label: 'Number of travelers', inputMode: 'numeric' },
  { name: 'budget', label: 'Budget', inputMode: 'decimal' },
  { name: 'currency', label: 'Currency' },
  { name: 'interests', label: 'Interests', max: 500, optional: true },
  { name: 'lodging', label: 'Lodging', max: 200, optional: true },
  { name: 'transportation', label: 'Transportation', max: 200, optional: true },
]

interface Props {
  accountId: string
  savedRevision?: { trip_id: string; revision: number }
  initial: TripDraft
  preferences?: TravelPreferences | null
  extracted?: Partial<TripDraft>
  itinerary?: Itinerary
  proposalBudget?: TripBudget
  blocked?: boolean
  onCancel?: () => void
  onConflict?: () => void
  onSave: (input: TripInput) => Promise<void>
}

type Review = ReturnType<typeof reviewDraft> & { budget?: TripBudget }

function generationError(failure: unknown) {
  if (!(failure instanceof ApiError)) return 'Could not reach the itinerary service. Try again.'
  if (failure.code === 'itinerary_duration') return aiItineraryDurationMessage
  if (failure.code === 'offline_destination') {
    return 'The offline demo supports London, Paris, Kyoto, Dubai, and Abu Dhabi. This fixture limit applies only to offline testing. You can still use manual planning for this destination.'
  }
  switch (failure.status) {
    case 401: return 'Your session expired. Sign in again.'
    case 404: return 'This saved trip is unavailable.'
    case 422: return 'The itinerary could not be generated. Try a shorter trip, revise the details, or use manual planning.'
    case 429: return 'The daily AI allowance or provider capacity has been reached. Try again later.'
    case 504: return 'Itinerary generation timed out. Try again.'
    default: return 'The service could not provide a usable itinerary. Try again or use manual planning.'
  }
}

export function TripEditor({
  accountId, savedRevision, initial, preferences, extracted, itinerary, proposalBudget, blocked, onCancel, onConflict, onSave,
}: Props) {
  const [draft, setDraft] = useState(initial)
  const [errors, setErrors] = useState<DraftErrors>({})
  const [preview, setPreview] = useState<Review | null>(() => proposalBudget
    ? { ...reviewDraft(initial, itinerary), budget: proposalBudget } : null)
  const [reviewing, setReviewing] = useState(Boolean(proposalBudget))
  const [generating, setGenerating] = useState(false)
  const generationPending = useRef(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [expenseDraft, setExpenseDraft] = useState<ExpenseDraft>({})
  const [activitiesEdited, setActivitiesEdited] = useState(false)
  const [showExpenseErrors, setShowExpenseErrors] = useState(false)
  const touched = useRef(new Set<Field>())
  const form = useRef<HTMLFormElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const returning = useRef(false)
  const lastExtraction = useRef(extracted)
  const incompleteActivity = preview?.itinerary.days.some(day => [...day.morning, ...day.afternoon, ...day.evening]
    .some(activity => !activity.title.trim()))
  const invalidExpense = preview?.itinerary.days.some(day => Object.values(expenseDraft[day.date] ?? {})
    .some(value => !decimalAmountPattern.test(value)))
  const draftItinerary = preview && { ...preview.itinerary, days: preview.itinerary.days.map(day => expenseDraft[day.date]
    ? { ...day, expenses: { ...day.expenses, ...expenseDraft[day.date] } }
    : day) }
  const { preview: enrichment, pending: admissionPending } = useAttractionPreview(accountId, reviewing && preview && draftItinerary
    && !incompleteActivity && !invalidExpense ? { ...preview.fields, itinerary: draftItinerary } : null, true)
  const reviewBudget = enrichment?.budget_summary
    ?? (!activitiesEdited && Object.keys(expenseDraft).length === 0 ? preview?.budget : undefined)

  useEffect(() => {
    if (!extracted || lastExtraction.current === extracted) return
    lastExtraction.current = extracted
    for (const field of Object.keys(extracted) as Field[]) touched.current.add(field)
    setDraft(current => ({ ...current, ...extracted }))
    setErrors({})
    setReviewing(false)
  }, [extracted])

  useEffect(() => {
    if (!preferences) return
    setDraft(current => {
      const next = { ...current }
      for (const field of preferenceFields) {
        if (!touched.current.has(field) && !current[field]) next[field] = preferences[field] ?? ''
      }
      return next
    })
  }, [preferences])

  useEffect(() => {
    if (reviewing) heading.current?.focus()
    else if (returning.current) {
      returning.current = false
      form.current?.querySelector('input')?.focus()
    }
  }, [reviewing])

  function change(field: Field, value: string) {
    touched.current.add(field)
    setDraft(current => ({ ...current, [field]: value }))
    setErrors(current => ({ ...current, [field]: undefined }))
  }

  function validateForm() {
    const issues = validateDraft(draft)
    setErrors(issues)
    const first = fields.find(field => issues[field.name])
    if (first) {
      form.current?.querySelector<HTMLElement>(`#trip-${first.name}`)?.focus()
      return false
    }
    return true
  }

  function review(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (generationPending.current || blocked || !validateForm()) return
    setError('')
    setPreview(reviewDraft(draft, preview && !preview.budget ? preview.itinerary : itinerary))
    setReviewing(true)
  }

  async function generate() {
    if (generationPending.current || busy || blocked) return
    if (!savedRevision && !reviewing && !validateForm()) return
    const extractionAtStart = lastExtraction.current
    const fields = savedRevision ? fieldsFromDraft(initial) : reviewing && preview
      ? preview.fields : fieldsFromDraft(draft)
    if (exceedsAiDuration(fields)) {
      setError(aiItineraryDurationMessage)
      return
    }
    generationPending.current = true
    setGenerating(true)
    setError('')
    try {
      const result = await tripApi.generate(accountId, savedRevision ?? { trip: fields })
      if (lastExtraction.current !== extractionAtStart) return
      setExpenseDraft({})
      setActivitiesEdited(false)
      setShowExpenseErrors(false)
      setPreview({ fields, itinerary: result.itinerary, addedDays: false, budget: result.budget_summary })
      setReviewing(true)
      if (reviewing) heading.current?.focus()
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 409 && onConflict) onConflict()
      else setError(generationError(failure))
    } finally {
      generationPending.current = false
      setGenerating(false)
    }
  }

  function backToForm(discard = false) {
    returning.current = true
    setReviewing(false)
    setError('')
    if (discard) {
      setPreview(null)
      setExpenseDraft({})
      setShowExpenseErrors(false)
    }
  }

  async function save() {
    if (!preview || busy || generationPending.current || blocked) return
    if (incompleteActivity) {
      setError('Enter a title for each activity before saving.')
      const title = Array.from(document.querySelectorAll<HTMLInputElement>('.itinerary-days input[required]'))
        .find(input => !input.value.trim())
      const editor = title?.closest('details')
      if (editor) editor.open = true
      title?.focus()
      return
    }
    for (const day of preview.itinerary.days) {
      const invalid = expenseCategories.find(category => {
        const value = expenseDraft[day.date]?.[category]
        return value !== undefined && !decimalAmountPattern.test(value)
      })
      if (invalid) {
        setShowExpenseErrors(true)
        setError('Review the highlighted expense estimate before saving.')
        const input = document.getElementById(`expense-${day.date}-${invalid}`)
        const details = input?.closest('details')
        if (details) details.open = true
        input?.focus()
        return
      }
    }
    setBusy(true)
    setError('')
    try {
      await onSave({ ...preview.fields, itinerary: enrichment?.itinerary ?? draftItinerary ?? preview.itinerary })
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 409 && onConflict) onConflict()
      else setError(tripError(failure, 'save'))
    } finally {
      setBusy(false)
    }
  }

  if (reviewing && preview) return (
    <section className="trip-stack" aria-labelledby="trip-preview-title" aria-busy={busy}>
      <h2 id="trip-preview-title" ref={heading} tabIndex={-1}>
        {proposalBudget ? 'Review assistant proposal' : preview.budget ? 'Review AI itinerary draft' : itinerary ? 'Review trip changes' : 'Synthetic itinerary preview'}
      </h2>
      <h3>{preview.fields.destination}</h3>
      {proposalBudget && <p>Verify AI suggestions and estimated expenses independently before saving.</p>}
      {preview.addedDays && <StatusPanel variant="empty" title="Synthetic activities are examples and are unverified." />}
      {itinerary && initial.currency !== preview.fields.currency &&
        <p>Existing expense amounts keep their numeric values when the currency changes.</p>}
      <TripFacts trip={preview.fields} />
      {(itinerary || preview.budget) && <DailyExpenseEditor days={preview.itinerary.days} currency={preview.fields.currency} changes={expenseDraft}
        disabled={busy || generating || blocked} showErrors={showExpenseErrors}
        onChange={(date, category, amount) => setExpenseDraft(current => ({
          ...current, [date]: { ...current[date], [category]: amount },
        }))} />}
      {error && <StatusPanel variant="error" title={error} />}
      <div className="button-row">
        <button className="button button-primary" type="button" disabled={busy || generating || blocked} onClick={() => void save()}>
          {busy ? 'Saving…' : itinerary ? 'Save changes' : 'Save trip'}
        </button>
        {!proposalBudget && <button type="button" className="button button-outline" disabled={busy || generating}
          onClick={() => backToForm()}>Back to form</button>}
        {preview.budget && !proposalBudget && <>
          <button type="button" className="button button-outline" disabled={busy || generating || blocked}
            onClick={() => void generate()}>Regenerate AI itinerary</button>
          <button type="button" className="button button-outline" disabled={busy || generating}
            onClick={() => backToForm(true)}>Discard AI draft</button>
        </>}
        {onCancel && <button type="button" className="button button-outline" disabled={busy || generating} onClick={onCancel}>Cancel edits</button>}
      </div>
      {busy && <span role="status">Saving trip…</span>}
      {generating && <span role="status">Generating itinerary…</span>}
      <ItineraryView itinerary={preview.itinerary} enrichedItinerary={enrichment?.itinerary} admissionPending={admissionPending} travelers={preview.fields.travelers}
        accountId={accountId} destination={preview.fields.destination}
        disabled={busy || generating || blocked}
        onChange={next => {
          setError('')
          setActivitiesEdited(true)
          setPreview(current => current && { ...current, itinerary: next })
        }} />
      {reviewBudget && <BudgetSummary totals={reviewBudget} daily={reviewBudget.daily_estimates}
        title={proposalBudget ? 'Proposed budget estimates' : 'Budget estimates'} />}
    </section>
  )

  return (
    <form className="account-form trip-form" ref={form} onSubmit={review} noValidate>
      <div className="trip-form-grid">
        {fields.map(({ name, label, type, inputMode, max, optional }) => {
          const id = `trip-${name}`
          const common = {
            id, name, value: draft[name], required: !optional, disabled: generating,
            'aria-invalid': Boolean(errors[name]),
            'aria-describedby': errors[name] ? `${id}-error` : undefined,
          }
          return (
            <div className="form-field" key={name}>
              <label htmlFor={id}>{label}{optional && <span className="trip-optional"> (optional)</span>}</label>
              {name === 'currency' ? (
                <select {...common} onChange={event => change(name, event.target.value)}>
                  <option value="">Select currency</option>
                  {currencies.map(currency => <option key={currency}>{currency}</option>)}
                </select>
              ) : (
                <input {...common} type={type ?? 'text'} inputMode={inputMode} maxLength={max}
                  onChange={event => change(name, event.target.value)} />
              )}
              {errors[name] && <span id={`${id}-error`} className="trip-field-error" role="alert">{errors[name]}</span>}
            </div>
          )
        })}
      </div>
      {error && <StatusPanel variant="error" title={error} />}
      {generating && <span role="status">Generating itinerary…</span>}
      <p>AI itineraries cover up to 30 inclusive days. {savedRevision && 'Regeneration uses the saved inputs at this revision.'}</p>
      <div className="button-row">
        <button type="submit" className="button button-primary" disabled={generating || blocked}>
          {itinerary ? 'Review changes' : 'Preview itinerary'}
        </button>
        <button type="button" className="button button-outline" disabled={generating || blocked}
          onClick={() => void generate()}>{savedRevision ? 'Regenerate from saved trip' : 'Generate AI itinerary'}</button>
        {preview?.budget && <button type="button" className="button button-outline" disabled={generating}
          onClick={() => { setError(''); setReviewing(true) }}>Return to AI draft</button>}
        {onCancel && <button type="button" className="button button-outline" disabled={generating} onClick={onCancel}>Cancel edits</button>}
      </div>
    </form>
  )
}
