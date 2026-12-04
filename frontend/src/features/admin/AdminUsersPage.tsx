import { useEffect, useState, type FormEvent } from 'react'
import { StatusPanel } from '../../components/StatusPanel'
import { useAuth } from '../auth/session'
import { adminError, emptyFilters, listUsers, setAccountStatus, type ManagedAccount, type Page } from './adminApi'
import { CatalogPagination } from './CatalogPagination'
import '../../styles/admin.css'

export function AdminUsersPage() {
  const auth = useAuth()
  return auth.status === 'signed-in' ? <Users key={auth.account.id} accountId={auth.account.id} /> : null
}

function Users({ accountId }: { accountId: string }) {
  const [filters, setFilters] = useState(emptyFilters)
  const [query, setQuery] = useState(emptyFilters)
  const [offset, setOffset] = useState(0)
  const [version, setVersion] = useState(0)
  const [page, setPage] = useState<Page<ManagedAccount>>()
  const [loadError, setLoadError] = useState('')
  const [mutationError, setMutationError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => { document.title = 'Users | AI Travel Planner' }, [])
  useEffect(() => {
    const controller = new AbortController()
    setPage(undefined)
    setLoadError('')
    listUsers(accountId, offset, query, controller.signal).then(
      result => { if (!controller.signal.aborted) setPage(result) },
      error => { if (!controller.signal.aborted) setLoadError(adminError(error, 'Could not load accounts.')) },
    )
    return () => controller.abort()
  }, [accountId, offset, query, version])

  function search(event: FormEvent) {
    event.preventDefault()
    setOffset(0)
    setQuery({ ...filters, q: filters.q.trim() })
  }

  async function toggle(user: ManagedAccount) {
    const action = user.is_active ? 'Deactivate' : 'Activate'
    const effect = user.is_active ? ' This will revoke their sessions.' : ''
    if (busy || !window.confirm(action + ' ' + user.email + '?' + effect)) return
    setBusy(true)
    setMutationError('')
    setNotice('')
    try {
      await setAccountStatus(accountId, user.id, !user.is_active)
      setNotice(user.is_active ? 'Account deactivated. Existing sessions were revoked.' : 'Account activated.')
      setVersion(current => current + 1)
    } catch (error) {
      setMutationError(adminError(error, 'Could not change account status.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="page">
      <header className="page-header"><h1 id="page-title" tabIndex={-1}>Users</h1></header>
      <form className="trip-form admin-form" onSubmit={search}>
        <div className="trip-form-grid">
          <label>Search by name or email<input id="admin-user-search" type="search" value={filters.q} maxLength={320}
            onChange={event => setFilters({ ...filters, q: event.currentTarget.value })} /></label>
          <label>Role<select id="admin-user-role" value={filters.role} onChange={event => setFilters({ ...filters, role: event.currentTarget.value })}>
            <option value="">All roles</option><option value="user">Traveler</option><option value="admin">Administrator</option>
          </select></label>
          <label>Status<select id="admin-user-status" value={filters.is_active} onChange={event => setFilters({ ...filters, is_active: event.currentTarget.value })}>
            <option value="">All statuses</option><option value="true">Active</option><option value="false">Inactive</option>
          </select></label>
        </div>
        <div className="button-row"><button className="button button-primary" disabled={busy}>Search users</button></div>
      </form>
      {notice && <StatusPanel variant="success" title={notice} />}
      {mutationError && <StatusPanel variant="error" title={mutationError} />}
      {loadError ? <StatusPanel variant="error" title={loadError}>
        <button className="button button-outline" onClick={() => setVersion(current => current + 1)}>Retry users</button>
      </StatusPanel> : !page ? <StatusPanel variant="loading" title="Loading users…" /> : <>
        {page.items.length === 0 ? <StatusPanel variant="empty" title="No accounts match these filters." /> :
          <ul className="admin-records" aria-label="User accounts">{page.items.map(user => (
            <li key={user.id} className="admin-record">
              <div><strong>{user.name || user.email}</strong>{user.name && <div>{user.email}</div>}
                <p>{user.role === 'admin' ? 'Administrator' : 'Traveler'} · {user.is_active ? 'Active' : 'Inactive'}</p></div>
              {user.id === accountId ? <span>Your account</span> :
                <button className="button button-outline" disabled={busy} onClick={() => void toggle(user)}
                  aria-label={(user.is_active ? 'Deactivate ' : 'Activate ') + user.email}>
                  {user.is_active ? 'Deactivate' : 'Activate'}
                </button>}
            </li>
          ))}</ul>}
        <CatalogPagination offset={offset} hasMore={page.has_more} disabled={busy} setOffset={setOffset} />
      </>}
    </div>
  )
}
