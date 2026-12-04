import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router'
import { StatusPanel } from '../../components/StatusPanel'
import { ApiError, useAuth } from '../auth/session'
import { draftFromTrip, fieldsFromDraft } from '../planner/tripDraft'
import { TripEditor } from '../planner/TripEditor'
import { ItineraryView, TripFacts } from './ItineraryView'
import { BudgetSummary } from './BudgetSummary'
import { tripApi, tripError, type TripDetail } from './tripApi'
import { useAttractionPreview } from './useAttractionPreview'

export function TripPage() {
  const auth = useAuth()
  const { tripId } = useParams()
  return auth.status === 'signed-in' && tripId
    ? <Trip key={`${auth.account.id}:${tripId}`} accountId={auth.account.id} id={tripId} />
    : null
}

function Trip({ accountId, id }: { accountId: string; id: string }) {
  const [trip, setTrip] = useState<TripDetail | null>(null)
  const { preview: enrichment, pending: admissionPending } = useAttractionPreview(accountId, trip
    ? { ...fieldsFromDraft(draftFromTrip(trip)), itinerary: trip.itinerary } : null)
  const itinerary = enrichment?.itinerary ?? trip?.itinerary
  const budget = enrichment?.budget_summary ?? trip?.budget_summary
  const [error, setError] = useState('')
  const [mutationError, setMutationError] = useState('')
  const [notice, setNotice] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [editing, setEditing] = useState(false)
  const [conflict, setConflict] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const [downloadError, setDownloadError] = useState('')
  const pdfRequest = useRef<AbortController | null>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const cancelButton = useRef<HTMLButtonElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const navigate = useNavigate()
  const { state } = useLocation()

  useEffect(() => () => pdfRequest.current?.abort(), [])

  useEffect(() => {
    document.title = `${trip?.destination ?? 'Trip details'} | AI Travel Planner`
  }, [trip?.destination])
  useEffect(() => {
    let current = true
    tripApi.get(accountId, id).then(
      result => { if (current) setTrip(result) },
      failure => { if (current) setError(tripError(failure, 'read')) },
    )
    return () => { current = false }
  }, [accountId, id, attempt])

  function reload() {
    setEditing(false)
    setConflict(false)
    setTrip(null)
    setError('')
    setMutationError('')
    setNotice('')
    setAttempt(current => current + 1)
    heading.current?.focus()
  }

  async function remove() {
    if (!trip || deleting || conflict) return
    setDeleting(true)
    setNotice('')
    setMutationError('')
    try {
      await tripApi.remove(accountId, id, trip.revision)
      dialog.current?.close()
      navigate('/trips', { replace: true, state: { tripNotice: 'Trip deleted.' } })
    } catch (failure) {
      dialog.current?.close()
      if (failure instanceof ApiError && failure.status === 409) setConflict(true)
      else setMutationError(tripError(failure, 'delete'))
    } finally {
      setDeleting(false)
    }
  }

  async function downloadPdf() {
    if (pdfRequest.current) return
    const controller = new AbortController()
    pdfRequest.current = controller
    setDownloading(true)
    setDownloadError('')
    try {
      const { filename, blob } = await tripApi.pdf(accountId, id, controller.signal)
      if (controller.signal.aborted) return
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = filename
      document.body.append(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (failure) {
      if (!controller.signal.aborted) setDownloadError(
        failure instanceof ApiError && (failure.status === 401 || failure.status === 404)
          ? tripError(failure, 'read') : 'The itinerary PDF could not be downloaded. Try again.',
      )
    } finally {
      pdfRequest.current = null
      if (!controller.signal.aborted) setDownloading(false)
    }
  }

  return (
    <div className="page trip-stack">
      <header className="page-header">
        <h1 id="page-title" tabIndex={-1} ref={heading}>{trip?.destination ?? 'Trip details'}</h1>
        <p><Link to="/trips">Back to My trips</Link></p>
      </header>
      {(notice || (!editing && !conflict && attempt === 0 && state?.tripNotice === 'Trip saved.')) &&
        <StatusPanel variant="success" title={notice || 'Trip saved.'} />}
      {error && <StatusPanel variant="error" title={error}>
        <button type="button" className="button button-outline" onClick={reload}>Retry</button>
      </StatusPanel>}
      {!error && !trip && <StatusPanel variant="loading" title="Loading trip…" />}
      {conflict && <StatusPanel variant="error" title="This trip changed since you opened it.">
        <p>Reload and review the latest saved trip before trying again. Reloading discards unsaved edits.</p>
        <button type="button" className="button button-outline" onClick={reload}>Reload saved trip</button>
      </StatusPanel>}
      {mutationError && <StatusPanel variant="error" title={mutationError}>
        <button type="button" className="button button-outline" onClick={reload}>Reload saved trip</button>
      </StatusPanel>}
      {trip && (editing ? (
        <TripEditor accountId={accountId} savedRevision={{ trip_id: id, revision: trip.revision }}
          initial={draftFromTrip(trip)} itinerary={itinerary} blocked={conflict}
          onCancel={() => { setEditing(false); heading.current?.focus() }}
          onConflict={() => { setNotice(''); setConflict(true) }}
          onSave={async input => {
            const saved = await tripApi.update(accountId, id, trip.revision, input)
            setTrip(saved)
            setEditing(false)
            setNotice('Changes saved.')
            heading.current?.focus()
          }} />
      ) : (
        <>
          <TripFacts trip={trip} />
          <div className="button-row">
            <button type="button" className="button button-primary" disabled={conflict}
              onClick={() => { setNotice(''); setEditing(true); heading.current?.focus() }}>Edit trip</button>
            <button type="button" className="button button-outline" disabled={conflict || Boolean(mutationError)}
              onClick={event => { event.currentTarget.focus(); dialog.current?.showModal(); cancelButton.current?.focus() }}>Delete trip</button>
            <button type="button" className="button button-outline" disabled={downloading}
              onClick={() => void downloadPdf()}>{downloading ? 'Preparing PDF…' : 'Download PDF'}</button>
          </div>
          {downloadError && <StatusPanel variant="error" title={downloadError} />}
          <h2>Itinerary</h2>
          <ItineraryView itinerary={itinerary ?? trip.itinerary} travelers={trip.travelers} admissionPending={admissionPending} accountId={accountId} destination={trip.destination} />
          {budget && <BudgetSummary totals={budget} daily={budget.daily_estimates} title="Trip budget" />}
        </>
      ))}
      <dialog ref={dialog} className="trip-delete-dialog" aria-labelledby="delete-trip-title"
        onCancel={event => { if (deleting) event.preventDefault() }}>
        <h2 id="delete-trip-title">Delete this trip?</h2>
        <p>{trip?.destination} and its saved itinerary will be removed.</p>
        <div className="button-row">
          <button type="button" ref={cancelButton} className="button button-outline" disabled={deleting}
            onClick={() => dialog.current?.close()}>Keep trip</button>
          <button type="button" className="button button-danger" disabled={deleting} onClick={() => void remove()}>
            {deleting ? 'Deleting…' : 'Confirm deletion'}
          </button>
        </div>
      </dialog>
    </div>
  )
}
