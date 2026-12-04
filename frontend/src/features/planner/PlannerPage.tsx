import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { StatusPanel } from '../../components/StatusPanel'
import { useAuth } from '../auth/session'
import { getProfile, type TravelPreferences } from '../profile/profileApi'
import { tripApi } from '../trips/tripApi'
import { emptyDraft, type TripDraft } from './tripDraft'
import { TripEditor } from './TripEditor'
import { DestinationRecommendations } from './DestinationRecommendations'
import { ExtractionPanel } from './ExtractionPanel'

export function PlannerPage() {
  const auth = useAuth()
  return auth.status === 'signed-in' ? <Planner key={auth.account.id} accountId={auth.account.id} /> : null
}

function Planner({ accountId }: { accountId: string }) {
  const [preferences, setPreferences] = useState<TravelPreferences | null>(null)
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [applied, setApplied] = useState<Partial<TripDraft>>()
  const navigate = useNavigate()

  useEffect(() => { document.title = 'Trip planner | AI Travel Planner' }, [])
  useEffect(() => {
    let current = true
    getProfile(accountId).then(
      result => { if (current) setPreferences(result) },
      () => { if (current) setFailed(true) },
    )
    return () => { current = false }
  }, [accountId, attempt])

  return (
    <div className="page">
      <header className="page-header">
        <h1 id="page-title" tabIndex={-1}>Trip planner</h1>
        <p>Enter your trip details, then review an AI or synthetic itinerary before saving.</p>
      </header>
      {!preferences && (failed ? (
        <StatusPanel variant="error" title="Saved preferences could not be loaded. You can enter them here.">
          <button type="button" className="button button-outline" onClick={() => { setFailed(false); setAttempt(attempt + 1) }}>
            Retry preferences
          </button>
        </StatusPanel>
      ) : <span role="status">Loading saved preferences…</span>)}
      <DestinationRecommendations accountId={accountId} onSelect={destination => setApplied({ destination })} />
      <ExtractionPanel accountId={accountId} onApply={setApplied} />
      <TripEditor accountId={accountId} initial={emptyDraft} preferences={preferences} extracted={applied} onSave={async input => {
        const trip = await tripApi.create(accountId, input)
        navigate(`/trips/${trip.id}`, { state: { tripNotice: 'Trip saved.' } })
      }} />
    </div>
  )
}
