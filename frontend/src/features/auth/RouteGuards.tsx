import { useEffect, useState } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router'
import { StatusPanel } from '../../components/StatusPanel'
import { authMessage, checkAccount, restoreSession, useAuth } from './session'

export function WorkspaceGate() {
  const auth = useAuth()
  const location = useLocation()
  const accountId = auth.status === 'signed-in' ? auth.account.id : undefined
  const administratorPage = location.pathname === '/admin' || location.pathname.startsWith('/admin/')
  useEffect(() => {
    if (!accountId || administratorPage) return
    function recheck() {
      // Leave transient connection errors to the page making the API request.
      void checkAccount(accountId!).catch(() => undefined)
    }
    recheck()
    window.addEventListener('focus', recheck)
    return () => window.removeEventListener('focus', recheck)
  }, [accountId, administratorPage, location.pathname])
  if (auth.status === 'signed-in') return <Outlet />
  if (auth.status === 'guest') return <Navigate replace to="/login" state={{ from: location.pathname + location.search }} />
  return (
    <main id="main-content" tabIndex={-1} className="public-main">
      {auth.status === 'loading'
        ? <StatusPanel variant="loading" title="Checking your session…" />
        : <StatusPanel variant="error" title={auth.message}>
            <button type="button" className="button button-outline" onClick={() => void restoreSession()}>Retry</button>
          </StatusPanel>}
    </main>
  )
}

export function AdministratorGate() {
  const auth = useAuth()
  const { pathname } = useLocation()
  if (auth.status !== 'signed-in') return null
  if (auth.account.role !== 'admin') return <Navigate replace to="/dashboard" />
  return <ReviewAdministrator key={`${auth.account.id}:${pathname}`} accountId={auth.account.id} />
}

function ReviewAdministrator({ accountId }: { accountId: string }) {
  const [allowed, setAllowed] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let current = true
    checkAccount(accountId).then(
      account => { if (current) setAllowed(account.role === 'admin') },
      failure => { if (current) setError(authMessage(failure, 'restore')) },
    )
    return () => { current = false }
  }, [accountId, attempt])

  useEffect(() => {
    if (allowed) document.getElementById('page-title')?.focus({ preventScroll: true })
  }, [allowed])

  if (allowed) return <Outlet />
  if (error) return (
    <StatusPanel variant="error" title={error}>
      <button className="button button-outline" onClick={() => { setError(''); setAttempt(attempt + 1) }}>Retry</button>
    </StatusPanel>
  )
  return <StatusPanel variant="loading" title="Checking administrator access…" />
}
