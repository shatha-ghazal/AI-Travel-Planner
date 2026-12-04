import { useEffect, useState, type FormEvent } from 'react'
import { StatusPanel } from '../../components/StatusPanel'
import { useAuth } from '../auth/session'
import { adminError, type Page } from './adminApi'
import { CatalogPagination } from './CatalogPagination'
import { activityKinds, emptyActivityFilters, eventCodes, getActivity, readableCode, utcEventTime, type ActivityEvent } from './reportingApi'
import '../../styles/admin.css'

export function AdminActivityPage() {
  const auth = useAuth()
  return auth.status === 'signed-in' ? <Activity key={auth.account.id} accountId={auth.account.id} /> : null
}

function Activity({ accountId }: { accountId: string }) {
  const [filters, setFilters] = useState(emptyActivityFilters)
  const [query, setQuery] = useState(emptyActivityFilters)
  const [offset, setOffset] = useState(0)
  const [version, setVersion] = useState(0)
  const [page, setPage] = useState<Page<ActivityEvent>>()
  const [loadError, setLoadError] = useState('')
  const [filterError, setFilterError] = useState('')
  const codes = filters.kind ? eventCodes[filters.kind as keyof typeof eventCodes] : Object.values(eventCodes).flat()

  useEffect(() => { document.title = 'System and audit activity | AI Travel Planner' }, [])
  useEffect(() => {
    const controller = new AbortController()
    setPage(undefined)
    setLoadError('')
    getActivity(accountId, offset, query, controller.signal).then(
      result => { if (!controller.signal.aborted) setPage(result) },
      failure => { if (!controller.signal.aborted) setLoadError(adminError(failure, 'Could not load activity.')) },
    )
    return () => controller.abort()
  }, [accountId, offset, query, version])

  function search(event: FormEvent) {
    event.preventDefault()
    if (filters.since && filters.before && filters.since >= filters.before) {
      setFilterError('The start date must come before the end date.')
      return
    }
    setFilterError('')
    setOffset(0)
    setQuery({ ...filters })
  }

  return <div className="page">
    <header className="page-header"><h1 id="page-title" tabIndex={-1}>System and audit activity</h1></header>
    <form className="trip-form admin-form" onSubmit={search}>
      <div className="trip-form-grid">
        <label>Event type<select id="activity-kind" value={filters.kind}
          onChange={event => setFilters({ ...filters, kind: event.currentTarget.value, code: '' })}>
          <option value="">All types</option>
          {Object.entries(activityKinds).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
        </select></label>
        <label>Event code<select id="activity-code" value={filters.code}
          onChange={event => setFilters({ ...filters, code: event.currentTarget.value })}>
          <option value="">All codes</option>
          {codes.map(code => <option key={code} value={code}>{readableCode(code)}</option>)}
        </select></label>
        <label>From date (UTC)<input type="date" value={filters.since}
          onChange={event => setFilters({ ...filters, since: event.currentTarget.value })} /></label>
        <label>Before date (UTC)<input type="date" value={filters.before}
          onChange={event => setFilters({ ...filters, before: event.currentTarget.value })} /></label>
      </div>
      {filterError && <StatusPanel variant="error" title={filterError} />}
      <div className="button-row"><button className="button button-primary">Apply filters</button></div>
    </form>
    {loadError ? <StatusPanel variant="error" title={loadError}>
      <button className="button button-outline" onClick={() => setVersion(current => current + 1)}>Retry activity</button>
    </StatusPanel> : !page ? <StatusPanel variant="loading" title="Loading activity…" /> : <>
      {page.items.length === 0 ? <StatusPanel variant="empty" title="No activity matches these filters." /> :
        <ul className="admin-records" aria-label="System and audit events">{page.items.map(event => (
          <li key={event.kind + event.id} className="admin-record">
            <div>
              <strong>{readableCode(event.code)}</strong>
              <p>{activityKinds[event.kind]} · {readableCode(event.component)}</p>
              {event.http_status !== null && <p>HTTP {event.http_status}</p>}
              {event.actor_id && <p>Actor ID {event.actor_id}</p>}
              {event.target_id && <p>Target ID {event.target_id}</p>}
            </div>
            <time dateTime={event.occurred_at}>{utcEventTime(event.occurred_at)}</time>
          </li>
        ))}</ul>}
      <CatalogPagination offset={offset} hasMore={page.has_more} disabled={false} setOffset={setOffset} />
    </>}
  </div>
}
