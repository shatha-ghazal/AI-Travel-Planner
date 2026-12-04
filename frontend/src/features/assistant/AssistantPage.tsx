import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { StatusPanel } from '../../components/StatusPanel'
import { useAuth } from '../auth/session'
import { TripEditor } from '../planner/TripEditor'
import { draftFromTrip } from '../planner/tripDraft'
import { tripApi, type TripDetail, type TripSummary } from '../trips/tripApi'
import { assistantApi, assistantError, type Thread, type ThreadSummary } from './assistantApi'
import '../../styles/assistant.css'

const pageSize = 50

export function AssistantPage() {
  const auth = useAuth()
  return auth.status === 'signed-in' ? <Assistant key={auth.account.id} account={auth.account.id} /> : null
}

function Assistant({ account }: { account: string }) {
  const [threads, setThreads] = useState<ThreadSummary[]>([])
  const [thread, setThread] = useState<Thread | null>(null)
  const [moreThreads, setMoreThreads] = useState(false)
  const [trips, setTrips] = useState<TripSummary[]>([])
  const [moreTrips, setMoreTrips] = useState(false)
  const [title, setTitle] = useState('')
  const [tripId, setTripId] = useState('')
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [proposal, setProposal] = useState<TripDetail | null>(null)
  const [conflict, setConflict] = useState(false)
  const pending = useRef(false)
  const dialog = useRef<HTMLDialogElement>(null)
  const questionInput = useRef<HTMLTextAreaElement>(null)
  const titleInput = useRef<HTMLInputElement>(null)
  const question = thread ? drafts[thread.id] ?? '' : ''

  async function run(label: string, action: () => Promise<void>) {
    if (pending.current) return
    pending.current = true
    setBusy(label)
    setError('')
    setNotice('')
    try {
      await action()
    } catch (failure) {
      setError(assistantError(failure))
    } finally {
      pending.current = false
      setBusy('')
    }
  }

  function loadThreads() {
    return run('Loading conversations…', async () => {
      const result = await assistantApi.list(account)
      setThreads(result)
      setMoreThreads(result.length === pageSize)
    })
  }

  useEffect(() => {
    document.title = 'Travel assistant | AI Travel Planner'
    void loadThreads()
  }, [account])

  function newConversation() {
    if (pending.current) return
    setThread(null)
    setError('')
    setNotice('')
    requestAnimationFrame(() => titleInput.current?.focus())
  }

  function openThread(id: string) {
    return run('Opening conversation…', async () => {
      const result = await assistantApi.get(account, id)
      setThread(result)
      requestAnimationFrame(() => questionInput.current?.focus())
    })
  }

  function record(result: Thread) {
    setThread(result)
    setThreads(current => [result, ...current.filter(item => item.id !== result.id)])
  }

  function create(event: FormEvent) {
    event.preventDefault()
    void run('Creating conversation…', async () => {
      record(await assistantApi.create(account, title.trim() || 'New conversation', tripId))
      setTitle('')
      setTripId('')
      requestAnimationFrame(() => questionInput.current?.focus())
    })
  }

  function send(event: FormEvent) {
    event.preventDefault()
    if (!thread || !question.trim()) return
    void run('Asking the travel assistant…', async () => {
      const response = await assistantApi.send(account, thread.id, question.trim())
      const earliest = response.messages[0]?.position ?? 0
      record({ ...response, messages: [...thread.messages.filter(item => item.position < earliest), ...response.messages] })
      setDrafts(current => ({ ...current, [thread.id]: '' }))
      requestAnimationFrame(() => questionInput.current?.focus())
    })
  }

  function remove() {
    if (!thread) return
    void run('Deleting conversation…', async () => {
      await assistantApi.remove(account, thread.id)
      dialog.current?.close()
      setThreads(current => current.filter(item => item.id !== thread.id))
      setThread(null)
      setNotice('Conversation deleted.')
      requestAnimationFrame(() => titleInput.current?.focus())
    })
  }

  if (proposal) return (
    <div className="page trip-stack">
      <h1 id="page-title" tabIndex={-1}>Travel assistant</h1>
      {conflict && <StatusPanel variant="error" title="The saved trip changed. Return to the conversation and ask for a new proposal." />}
      <TripEditor key={proposal.id + ':' + proposal.revision} accountId={account}
        initial={draftFromTrip(proposal)} itinerary={proposal.itinerary} proposalBudget={proposal.budget_summary}
        blocked={conflict} onConflict={() => setConflict(true)} onCancel={() => setProposal(null)}
        onSave={async input => {
          await tripApi.update(account, proposal.id, proposal.revision, input)
          setNotice('Trip changes saved.')
          setProposal(null)
        }} />
    </div>
  )

  return (
    <div className="page">
      <header className="page-header">
        <h1 id="page-title" tabIndex={-1}>Travel assistant</h1>
        <p>Ask about destinations, budgets, or an attached trip. Verify AI suggestions and estimates independently.</p>
      </header>
      <div className="assistant-layout">
        <aside className="trip-card assistant-history" aria-label="Conversation history">
          <h2>Conversations</h2>
          <button type="button" className="button button-outline" disabled={!!busy} onClick={newConversation}>New conversation</button>
          <ul>{threads.map(item => <li key={item.id}>
            <button type="button" className="button button-outline" disabled={!!busy}
              aria-current={thread?.id === item.id ? 'true' : undefined} onClick={() => void openThread(item.id)}>{item.title}</button>
          </li>)}</ul>
          {moreThreads && <button type="button" className="button button-outline" disabled={!!busy}
            onClick={() => void run('Loading conversations…', async () => {
              const result = await assistantApi.list(account, threads.length)
              setThreads([...threads, ...result.filter(item => !threads.some(current => current.id === item.id))])
              setMoreThreads(result.length === pageSize)
            })}>More conversations</button>}
        </aside>
        <section className="trip-stack" aria-label={thread?.title ?? 'New conversation'}>
          {busy && <StatusPanel variant="loading" title={busy} />}
          {error && <StatusPanel variant="error" title={error}>
            <button type="button" className="button button-outline" onClick={() => void (thread ? openThread(thread.id) : loadThreads())}>
              {thread ? 'Reload conversation' : 'Reload history'}
            </button>
          </StatusPanel>}
          {notice && <StatusPanel variant="success" title={notice} />}
          {!thread ? (
            <form className="account-form trip-card" onSubmit={create}>
              <h2>Start a conversation</h2>
              <label htmlFor="assistant-title">Conversation title</label>
              <input id="assistant-title" ref={titleInput} maxLength={100} value={title} disabled={!!busy}
                onChange={event => setTitle(event.target.value)} />
              <label htmlFor="assistant-trip">Attach a saved trip (optional)</label>
              <select id="assistant-trip" value={tripId} disabled={!!busy} onChange={event => setTripId(event.target.value)}>
                <option value="">No trip attached</option>
                {trips.map(trip => <option key={trip.id} value={trip.id}>{trip.destination} · {trip.start_date}</option>)}
              </select>
              {(!trips.length || moreTrips) && <button type="button" className="button button-outline" disabled={!!busy}
                onClick={() => void run('Loading saved trips…', async () => {
                  const result = await tripApi.list(account, pageSize, trips.length)
                  setTrips([...trips, ...result])
                  setMoreTrips(result.length === pageSize)
                  if (!result.length && !trips.length) setNotice('You have no saved trips to attach.')
                })}>{trips.length ? 'More saved trips' : 'Load saved trips'}</button>}
              <button className="button button-primary" disabled={!!busy}>Create conversation</button>
            </form>
          ) : (
            <>
              <header className="trip-card">
                <h2>{thread.title}</h2>
                <p>{thread.trip_id ? <Link to={`/trips/${thread.trip_id}`}>Open attached trip</Link> : 'No trip attached'}</p>
                <button type="button" className="button button-outline" disabled={!!busy}
                  onClick={() => dialog.current?.showModal()}>Delete conversation</button>
              </header>
              {(thread.messages[0]?.position ?? 0) > 1 && <button type="button" className="button button-outline" disabled={!!busy}
                onClick={() => void run('Loading earlier messages…', async () => {
                  const earlier = await assistantApi.get(account, thread.id, thread.messages[0].position)
                  setThread({ ...thread, messages: [...earlier.messages, ...thread.messages] })
                })}>Load earlier messages</button>}
              <ol className="assistant-messages" aria-label="Messages" aria-live="polite">
                {thread.messages.map(message => <li className="trip-card" key={message.position}>
                  <strong>{message.role === 'user' ? 'You' : 'Travel assistant'}</strong>
                  <p>{message.content}</p>
                  {message.proposal && (thread.trip_id === message.proposal.trip_id
                    ? <button type="button" className="button button-outline" disabled={!!busy}
                        onClick={() => void run('Loading proposal…', async () => {
                          setProposal(await assistantApi.proposal(account, thread.id, message.position))
                          setConflict(false)
                        })}>Review proposed changes for {message.proposal.change.date}</button>
                    : <p>The attached trip is unavailable.</p>)}
                </li>)}
              </ol>
              <form className="account-form trip-card" onSubmit={send}>
                <label htmlFor="assistant-question">Message</label>
                <textarea id="assistant-question" ref={questionInput} maxLength={1000} value={question} disabled={!!busy}
                  onChange={event => setDrafts(current => ({ ...current, [thread.id]: event.target.value }))} />
                {thread.trip_id && <p>Include a date in YYYY-MM-DD format to propose changes for that day.</p>}
                <button className="button button-primary" disabled={!!busy || !question.trim()}>Send</button>
              </form>
            </>
          )}
        </section>
      </div>
      <dialog ref={dialog} className="trip-delete-dialog" aria-labelledby="assistant-delete-title"
        onCancel={event => { if (pending.current) event.preventDefault() }}>
        <h2 id="assistant-delete-title">Delete this conversation?</h2>
        <div className="button-row">
          <button type="button" autoFocus className="button button-outline" disabled={!!busy}
            onClick={() => dialog.current?.close()}>Keep conversation</button>
          <button type="button" className="button button-danger" disabled={!!busy} onClick={remove}>Confirm deletion</button>
        </div>
        {error && <p role="alert">{error}</p>}
      </dialog>
    </div>
  )
}
