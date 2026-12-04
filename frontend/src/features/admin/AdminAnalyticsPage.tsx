import { useEffect, useState } from 'react'
import { StatusPanel } from '../../components/StatusPanel'
import { useAuth } from '../auth/session'
import { adminError } from './adminApi'
import { estimatedCostLabel, getAnalytics, readableCode, type AnalyticsReport, type CostPeriod } from './reportingApi'
import '../../styles/admin.css'

const integer = new Intl.NumberFormat()

function CountChart({ items }: { items: { label: string; count: number }[] }) {
  const max = Math.max(1, ...items.map(item => item.count))
  return <ul className="report-chart">{items.map(({ label, count }) => (
    <li key={label}>
      <span>{label}</span><strong>{integer.format(count)}</strong>
      <div className="report-track" aria-hidden="true">
        <div className="report-bar" style={{ width: (count / max * 100) + '%' }} />
      </div>
    </li>
  ))}</ul>
}

function Costs({ title, periods }: { title: string; periods: CostPeriod[] }) {
  return <details className="report-cost">
    <summary>{title}</summary>
    <ul className="report-rows">{[...periods].reverse().map(period => (
      <li key={period.utc_start}>
        <time dateTime={period.utc_start}>{period.utc_start}</time>
        <strong>{estimatedCostLabel(period)}</strong>
        <span>{period.priced_requests} of {period.provider_requests} requests priced</span>
      </li>
    ))}</ul>
  </details>
}

export function AdminAnalyticsPage() {
  const auth = useAuth()
  return auth.status === 'signed-in' ? <Analytics key={auth.account.id} accountId={auth.account.id} /> : null
}

function Analytics({ accountId }: { accountId: string }) {
  const [months, setMonths] = useState(6)
  const [attempt, setAttempt] = useState(0)
  const [report, setReport] = useState<AnalyticsReport>()
  const [error, setError] = useState('')

  useEffect(() => { document.title = 'Analytics | AI Travel Planner' }, [])
  useEffect(() => {
    const controller = new AbortController()
    setReport(undefined)
    setError('')
    getAnalytics(accountId, months, controller.signal).then(
      result => { if (!controller.signal.aborted) setReport(result) },
      failure => { if (!controller.signal.aborted) setError(adminError(failure, 'Could not load analytics.')) },
    )
    return () => controller.abort()
  }, [accountId, months, attempt])

  return <div className="page">
    <header className="page-header"><h1 id="page-title" tabIndex={-1}>Analytics</h1></header>
    <label className="report-filter">Reporting period (UTC)
      <select id="analytics-period" value={months} onChange={event => setMonths(Number(event.currentTarget.value))}>
        <option value="1">This month</option><option value="3">Last 3 months</option>
        <option value="6">Last 6 months</option><option value="12">Last 12 months</option>
      </select>
    </label>
    {error ? <StatusPanel variant="error" title={error}>
      <button className="button button-outline" onClick={() => setAttempt(current => current + 1)}>Retry analytics</button>
    </StatusPanel> : report ? <Report report={report} /> : <StatusPanel variant="loading" title="Loading analytics…" />}
  </div>
}

function Report({ report }: { report: AnalyticsReport }) {
  const cards: [string, number][] = [
    ['Total accounts', report.accounts], ['Active accounts', report.active_accounts], ['New traveler sign-ups', report.signups],
    ['Total saved trips', report.total_saved_trips], ['Trips saved in period', report.saved_trips],
    ['Successful AI itinerary operations', report.generated_itineraries], ['Sign-in sessions', report.sign_in_sessions],
    ['AI quota reservations', report.ai.requests], ['Accounts using AI', report.ai.active_accounts],
  ]
  const trends = [
    ['signups', 'Monthly traveler sign-ups'], ['saved_trips', 'Monthly saved trips'],
    ['generated_itineraries', 'Monthly AI itinerary operations'],
  ] as const
  return <>
    <p>From {report.from_utc} through {report.as_of_utc.slice(0, 10)} UTC. Counts include activity recorded so far today.</p>
    <dl className="report-kpis">{cards.map(([label, count]) => <div key={label}>
      <dt>{label}</dt><dd>{integer.format(count)}</dd>
    </div>)}</dl>
    <p>AI itinerary operations include generation and regeneration. Saved-trip counts reflect trips currently saved.</p>
    <div className="report-grid">
      {trends.map(([key, title]) => <section className="report-panel" key={key}>
        <h2>{title}</h2>
        <CountChart items={report.monthly.map(month => ({ label: month.utc_start.slice(0, 7), count: month[key] }))} />
      </section>)}
      <section className="report-panel">
        <h2>Popular destinations</h2>
        {report.popular_destinations.length ? <CountChart items={report.popular_destinations
          .map(destination => ({ label: destination.name, count: destination.saved_trips }))} /> :
          <p>No destinations meet the reporting threshold in this period.</p>}
        <p>A destination needs saved trips from at least three different owners.</p>
      </section>
      <section className="report-panel">
        <h2>AI outcomes</h2>
        {report.ai.requests ? <CountChart items={Object.entries(report.ai.outcomes)
          .map(([outcome, count]) => ({ label: readableCode(outcome), count }))} /> : <p>No AI requests in this period.</p>}
        <h3>AI operations</h3>
        <dl>{Object.entries(report.ai.operations).map(([operation, count]) => <div key={operation}>
          <dt>{readableCode(operation)}</dt><dd>{integer.format(count)}</dd>
        </div>)}</dl>
      </section>
      <section className="report-panel">
        <h2>Recorded tokens</h2>
        <dl>{Object.entries(report.ai.tokens).map(([label, token]) => <div key={label}>
          <dt>{label}</dt><dd>{token.total === null ? 'Unavailable' : integer.format(token.total)}</dd>
          <dd>{token.recorded} of {report.ai.requests} requests reported this field</dd>
        </div>)}</dl>
      </section>
    </div>
    <section className="report-panel">
      <h2>Estimated AI costs</h2>
      <p>USD estimates for recorded usage at paid rates. Actual charges are not measured here.</p>
      <Costs title="Monthly estimates (UTC)" periods={report.ai.monthly_cost} />
      <Costs title="Daily estimates (UTC, up to 30 days)" periods={report.ai.daily_cost} />
    </section>
  </>
}
