import { useEffect, useState } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router'
import { StatusPanel } from '../../components/StatusPanel'
import { useAuth } from '../auth/session'
import { tripApi, tripError, type TripSummary } from './tripApi'

const pageSize = 10

export function TripsPage() {
  const auth = useAuth()
  const [params] = useSearchParams()
  const requested = Number(params.get('page') ?? 1)
  const page = Number.isSafeInteger(requested) && requested >= 1 && requested <= Math.floor(Number.MAX_SAFE_INTEGER / pageSize)
    ? requested : 1
  return auth.status === 'signed-in'
    ? <TripList key={`${auth.account.id}:${page}`} accountId={auth.account.id} page={page} />
    : null
}

function TripList({ accountId, page }: { accountId: string; page: number }) {
  const [trips, setTrips] = useState<TripSummary[] | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const { state } = useLocation()

  useEffect(() => { document.title = 'My trips | AI Travel Planner' }, [])
  useEffect(() => {
    let current = true
    tripApi.list(accountId, pageSize + 1, (page - 1) * pageSize).then(
      result => { if (current) setTrips(result) },
      failure => { if (current) setError(tripError(failure, 'read')) },
    )
    return () => { current = false }
  }, [accountId, page, attempt])

  return (
    <div className="page trip-stack">
      <header className="page-header trip-list-header">
        <h1 id="page-title" tabIndex={-1}>My trips</h1>
        <Link to="/planner" className="button button-primary">Plan a trip</Link>
      </header>
      {state?.tripNotice === 'Trip deleted.' && <StatusPanel variant="success" title="Trip deleted." />}
      {error && <StatusPanel variant="error" title={error}>
        <button type="button" className="button button-outline" onClick={() => { setError(''); setAttempt(attempt + 1) }}>Retry</button>
      </StatusPanel>}
      {!error && !trips && <StatusPanel variant="loading" title="Loading trips…" />}
      {trips?.length === 0 && <StatusPanel variant="empty" title={page === 1 ? 'You have no saved trips.' : 'There are no trips on this page.'} />}
      {Boolean(trips?.length) && (
        <ul className="trip-list">
          {trips?.slice(0, pageSize).map(trip => (
            <li key={trip.id} className="trip-card">
              <h2><Link to={`/trips/${trip.id}`}>{trip.destination}</Link></h2>
              <p>{trip.start_date} to {trip.end_date}</p>
              <p>{trip.travelers} {trip.travelers === 1 ? 'traveler' : 'travelers'} · {trip.currency} {trip.budget}</p>
            </li>
          ))}
        </ul>
      )}
      {trips && (page > 1 || trips.length > pageSize) && (
        <nav className="button-row trip-pagination" aria-label="Trip pages">
          {page > 1 && <Link className="button button-outline" to={`?page=${page - 1}`}>Previous</Link>}
          <span aria-current="page">Page {page}</span>
          {trips.length > pageSize && <Link className="button button-outline" to={`?page=${page + 1}`}>Next</Link>}
        </nav>
      )}
    </div>
  )
}
