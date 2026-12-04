import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { StatusPanel } from '../../components/StatusPanel'
import { ApiError, authenticatedRequest, useAuth } from '../auth/session'
import { BudgetSummary } from '../trips/BudgetSummary'
import type { CurrencyBudget } from '../trips/budgetTypes'

type DashboardTrip = { id: string; destination: string; start_date: string; end_date: string }
interface DashboardData {
  name: string | null
  saved_trip_count: number
  upcoming_trip_count: number
  saved_trips: DashboardTrip[]
  upcoming_trips: DashboardTrip[]
  budgets: CurrencyBudget[]
}

export function DashboardPage() {
  const auth = useAuth()
  return auth.status === 'signed-in'
    ? <Dashboard key={auth.account.id} accountId={auth.account.id} />
    : null
}

function Dashboard({ accountId }: { accountId: string }) {
  const [dashboard, setDashboard] = useState<DashboardData | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => { document.title = 'Dashboard | AI Travel Planner' }, [])
  useEffect(() => {
    let current = true
    const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
    authenticatedRequest<DashboardData>(accountId, `/dashboard?timezone=${encodeURIComponent(timezone)}`).then(
      result => { if (current) setDashboard(result) },
      failure => {
        if (!current) return
        if (failure instanceof ApiError) {
          setError(failure.status === 401 ? 'Your session expired. Sign in again.' : 'The dashboard could not be loaded. Try again.')
        } else setError('Could not connect to the dashboard. Check your connection and try again.')
      },
    )
    return () => { current = false }
  }, [accountId, attempt])

  return (
    <div className="page trip-stack">
      <header className="page-header trip-list-header">
        <h1 id="page-title" tabIndex={-1}>{dashboard?.name ? `Welcome, ${dashboard.name}` : 'AI Travel Planner'}</h1>
        <Link className="button button-primary" to="/planner">Plan a trip</Link>
      </header>
      {error && <StatusPanel variant="error" title={error}>
        <button type="button" className="button button-outline" onClick={() => { setError(''); setAttempt(attempt + 1) }}>Retry</button>
      </StatusPanel>}
      {!dashboard && !error && <StatusPanel variant="loading" title="Loading your dashboard…" />}
      {dashboard && (
        <>
          <div className="dashboard-trips">
            <TripLinks title={`Upcoming trips (${dashboard.upcoming_trip_count})`} trips={dashboard.upcoming_trips}
              empty="You have no upcoming trips." />
            <TripLinks title={`Saved trips (${dashboard.saved_trip_count})`} trips={dashboard.saved_trips}
              empty="You have no saved trips." limit={5} />
          </div>
          <section className="trip-stack" aria-labelledby="dashboard-budgets">
            <h2 id="dashboard-budgets">Budget by currency</h2>
            {dashboard.budgets.length === 0 && <StatusPanel variant="empty" title="Save a trip to see its budget estimates." />}
            {dashboard.budgets.map(budget => (
              <BudgetSummary key={budget.currency} totals={budget}
                title={`${budget.currency} · ${budget.trip_count} ${budget.trip_count === 1 ? 'trip' : 'trips'}`} />
            ))}
          </section>
        </>
      )}
    </div>
  )
}

function TripLinks({ title, trips, empty, limit }: { title: string; trips: DashboardTrip[]; empty: string; limit?: number }) {
  return (
    <section className="trip-card">
      <h2>{title}</h2>
      {trips.length === 0 && <p>{empty}</p>}
      {trips.length > 0 && <ul className="dashboard-trip-links">
        {trips.slice(0, limit).map(trip => (
          <li key={trip.id}>
            <Link to={`/trips/${trip.id}`}>{trip.destination}</Link>
            <p><time dateTime={trip.start_date}>{trip.start_date}</time> to <time dateTime={trip.end_date}>{trip.end_date}</time></p>
          </li>
        ))}
      </ul>}
      {limit !== undefined && trips.length > 0 && <Link to="/trips">View all saved trips</Link>}
    </section>
  )
}
