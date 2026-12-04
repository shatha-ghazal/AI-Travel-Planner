import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { StatusPanel } from '../../components/StatusPanel'
import { administratorPages } from '../../layout/AdministratorNavigation'
import { useAuth } from '../auth/session'
import { adminError } from './adminApi'
import {
  activityKinds, emptyActivityFilters, estimatedCostLabel, getActivity, getAnalytics,
  readableCode, utcEventTime, type AnalyticsReport, type CostPeriod,
} from './reportingApi'
import '../../styles/admin.css'

const integer = new Intl.NumberFormat()
const loadOverview = (id: string, signal: AbortSignal) => getAnalytics(id, 1, signal)
const loadRecent = (id: string, signal: AbortSignal) => getActivity(id, 0, emptyActivityFilters, signal, 5)

function useSection<T>(accountId: string, load: (id: string, signal: AbortSignal) => Promise<T>, fallback: string) {
  const [result, setResult] = useState<T>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    setResult(undefined)
    setError('')
    load(accountId, controller.signal).then(
      data => { if (!controller.signal.aborted) setResult(data) },
      failure => { if (!controller.signal.aborted) setError(adminError(failure, fallback)) },
    )
    return () => controller.abort()
  }, [accountId, load, fallback, attempt])
  return { result, error, retry: () => setAttempt(value => value + 1) }
}

export function AdminDashboardPage() {
  const auth = useAuth()
  return auth.status === 'signed-in' ? <Dashboard key={auth.account.id} accountId={auth.account.id} /> : null
}

function Dashboard({ accountId }: { accountId: string }) {
  const overview = useSection(accountId, loadOverview, 'Could not load the administrative overview.')
  const recent = useSection(accountId, loadRecent, 'Could not load recent activity.')
  useEffect(() => { document.title = 'Admin dashboard | AI Travel Planner' }, [])

  return <div className="page">
    <header className="page-header"><h1 id="page-title" tabIndex={-1}>Admin dashboard</h1></header>
    <nav className="button-row" aria-label="Quick administration links">
      {administratorPages.filter(page => page.path !== '/admin').map(page => (
        <Link className="button button-outline" key={page.path} to={page.path}>{page.label}</Link>
      ))}
    </nav>
    <section className="admin-overview-section" aria-labelledby="admin-overview-heading">
      <h2 id="admin-overview-heading">Overview</h2>
      {overview.error ? <StatusPanel variant="error" title={overview.error}>
        <button type="button" className="button button-outline" onClick={overview.retry}>Retry overview</button>
      </StatusPanel> : overview.result ? <Overview report={overview.result} /> :
        <StatusPanel variant="loading" title="Loading overview…" />}
    </section>
    <section className="report-panel" aria-labelledby="admin-activity-heading">
      <h2 id="admin-activity-heading">Recent activity</h2>
      {recent.error ? <StatusPanel variant="error" title={recent.error}>
        <button type="button" className="button button-outline" onClick={recent.retry}>Retry recent activity</button>
      </StatusPanel> : !recent.result ? <StatusPanel variant="loading" title="Loading recent activity…" /> :
        recent.result.items.length ? <ul className="admin-records">
          {recent.result.items.map(event => <li key={event.kind + event.id} className="admin-record">
            <div>
              <strong>{readableCode(event.code)}</strong>
              <p>{activityKinds[event.kind]} · {readableCode(event.component)}
                {event.http_status !== null && ' · HTTP ' + event.http_status}</p>
            </div>
            <time dateTime={event.occurred_at}>{utcEventTime(event.occurred_at)}</time>
          </li>)}
        </ul> : <StatusPanel variant="empty" title="No recent administrative or system activity." />}
    </section>
  </div>
}

function CostSummary({ label, period }: { label: string; period: CostPeriod | undefined }) {
  return <div>
    <dt>{label}</dt>
    <dd>{period ? estimatedCostLabel(period) : 'Estimate unavailable'}</dd>
    {period && <dd>{period.priced_requests} of {period.provider_requests} requests priced</dd>}
  </div>
}

function Overview({ report }: { report: AnalyticsReport }) {
  const cards: [string, number][] = [
    ['Total accounts', report.accounts], ['Active accounts', report.active_accounts],
    ['Traveler registrations this month', report.signups], ['Total saved trips', report.total_saved_trips],
    ['Trips saved this month', report.saved_trips], ['Successful AI itinerary operations this month', report.generated_itineraries],
    ['AI quota reservations this month', report.ai.requests], ['Accounts using AI this month', report.ai.active_accounts],
  ]
  const tokens = report.ai.tokens.total

  return <>
    <p>Reporting month starts {report.from_utc} UTC. AI itinerary operations include generation and regeneration.</p>
    <dl className="report-kpis">{cards.map(([label, value]) => <div key={label}>
      <dt>{label}</dt><dd>{integer.format(value)}</dd>
    </div>)}</dl>
    <div className="report-grid">
      <section className="report-panel">
        <h2>AI usage</h2>
        <dl>
          <div><dt>Successful AI requests this month</dt><dd>{integer.format(report.ai.outcomes.success ?? 0)}</dd></div>
          <div><dt>Total recorded tokens this month</dt>
            <dd>{tokens.total === null ? 'Unavailable' : integer.format(tokens.total)}</dd>
            <dd>{tokens.recorded} of {report.ai.requests} requests reported total tokens</dd>
          </div>
        </dl>
      </section>
      <section className="report-panel">
        <h2>Estimated AI costs</h2>
        <p>USD estimates at paid rates. Actual charges are not measured here.</p>
        <dl>
          <CostSummary label="Today (UTC)" period={report.ai.daily_cost.at(-1)} />
          <CostSummary label="This month (UTC)" period={report.ai.monthly_cost.at(-1)} />
        </dl>
      </section>
      <section className="report-panel">
        <h2>Popular destinations</h2>
        {report.popular_destinations.length ? <ul className="report-rows">
          {report.popular_destinations.slice(0, 5).map(destination => <li key={destination.name}>
            <strong>{destination.name}</strong><span>{integer.format(destination.saved_trips)} saved trips</span>
          </li>)}
        </ul> : <p>No destinations meet the reporting threshold this month.</p>}
        <p>A destination needs saved trips from at least three different owners.</p>
      </section>
    </div>
  </>
}
