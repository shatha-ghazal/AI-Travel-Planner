import { useEffect, useRef, useState, type FormEvent } from 'react'
import { StatusPanel } from '../../components/StatusPanel'
import { ApiError, useAuth } from '../auth/session'
import { adminError, deleteDestination, listDestinations, saveDestination, type Destination, type Page } from './adminApi'
import { CatalogPagination } from './CatalogPagination'
import '../../styles/admin.css'

const empty = { name: '', recommendation: '' }

export function AdminDestinationsPage() {
  const auth = useAuth()
  return auth.status === 'signed-in' ? <Destinations key={auth.account.id} accountId={auth.account.id} /> : null
}

function Destinations({ accountId }: { accountId: string }) {
  const [offset, setOffset] = useState(0)
  const [version, setVersion] = useState(0)
  const [page, setPage] = useState<Page<Destination>>()
  const [fields, setFields] = useState(empty)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [formOpen, setFormOpen] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const nameField = useRef<HTMLInputElement>(null)
  const opener = useRef<HTMLButtonElement>(null)

  useEffect(() => { document.title = 'Destinations and recommendations | AI Travel Planner' }, [])
  useEffect(() => { if (formOpen) nameField.current?.focus() }, [formOpen])
  useEffect(() => {
    const controller = new AbortController()
    setPage(undefined)
    setLoadError('')
    listDestinations(accountId, offset, true, controller.signal).then(
      result => { if (!controller.signal.aborted) setPage(result) },
      failure => { if (!controller.signal.aborted) setLoadError(adminError(failure, 'Could not load destinations.')) },
    )
    return () => controller.abort()
  }, [accountId, offset, version])

  function open(destination?: Destination) {
    setFields(destination ? { name: destination.name, recommendation: destination.recommendation } : empty)
    setEditingId(destination?.id ?? null)
    setError('')
    if (formOpen) nameField.current?.focus()
    setFormOpen(true)
  }

  function close() {
    setFormOpen(false)
    opener.current?.focus()
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    const payload = { name: fields.name.trim(), recommendation: fields.recommendation.trim() }
    if (!payload.name || !payload.recommendation) {
      setError('Enter both a destination name and a recommendation.')
      return
    }
    setError('')
    setNotice('')
    setBusy(true)
    try {
      await saveDestination(accountId, editingId, payload)
      setNotice(editingId ? 'Destination updated.' : 'Destination added.')
      close()
      setVersion(current => current + 1)
    } catch (failure) {
      setError(failure instanceof ApiError && failure.status === 409
        ? 'A destination with that name already exists.' : adminError(failure, 'Could not save the destination.'))
    } finally {
      setBusy(false)
    }
  }

  async function remove(destination: Destination) {
    if (busy || !window.confirm('Remove ' + destination.name + ' from the catalog? Saved trips will be preserved.')) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await deleteDestination(accountId, destination.id)
      setNotice('Destination deleted.')
      if (editingId === destination.id) close()
      setVersion(current => current + 1)
    } catch (failure) {
      setError(adminError(failure, 'Could not delete the destination.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="page">
      <header className="page-header"><h1 id="page-title" tabIndex={-1}>Destinations and recommendations</h1></header>
      <div className="button-row"><button type="button" ref={opener} className="button button-primary" disabled={busy}
        onClick={() => open()}>Add destination</button></div>
      {notice && <StatusPanel variant="success" title={notice} />}
      {error && <StatusPanel variant="error" title={error} />}
      {formOpen && <form className="trip-form admin-form" aria-labelledby="catalog-editor" onSubmit={save}>
        <h2 id="catalog-editor">{editingId ? 'Edit destination' : 'New destination'}</h2>
        <label>Destination name<input id="catalog-name" ref={nameField} required maxLength={200} value={fields.name} disabled={busy}
          onChange={event => setFields({ ...fields, name: event.currentTarget.value })} /></label>
        <label>Recommendation<textarea id="catalog-recommendation" required maxLength={500} rows={3} value={fields.recommendation} disabled={busy}
          onChange={event => setFields({ ...fields, recommendation: event.currentTarget.value })} /></label>
        <div className="button-row">
          <button className="button button-primary" disabled={busy}>Save destination</button>
          <button type="button" className="button button-outline" disabled={busy} onClick={close}>Cancel editing</button>
        </div>
      </form>}
      {loadError ? <StatusPanel variant="error" title={loadError}>
        <button className="button button-outline" onClick={() => setVersion(current => current + 1)}>Retry destinations</button>
      </StatusPanel> : !page ? <StatusPanel variant="loading" title="Loading destinations…" /> : <>
        {page.items.length === 0 ? <StatusPanel variant="empty" title="No destinations on this page." /> :
          <ul className="admin-records" aria-label="Catalog destinations">{page.items.map(destination => (
            <li key={destination.id} className="admin-record">
              <div><strong>{destination.name}</strong><p>{destination.recommendation}</p></div>
              <div className="button-row">
                <button className="button button-outline" aria-label={'Edit ' + destination.name}
                  disabled={busy} onClick={() => open(destination)}>Edit</button>
                <button className="button button-outline" aria-label={'Delete ' + destination.name}
                  disabled={busy} onClick={() => void remove(destination)}>Delete</button>
              </div>
            </li>
          ))}</ul>}
        <CatalogPagination offset={offset} hasMore={page.has_more} disabled={busy} setOffset={setOffset} />
      </>}
    </div>
  )
}
