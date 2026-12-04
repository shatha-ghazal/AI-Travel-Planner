import { useEffect, useState, type FormEvent } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router'
import { StatusPanel } from '../../components/StatusPanel'
import { authMessage, registerAccount, signIn, signOut, useAuth } from './session'

export function AccountPage({ mode }: { mode: 'login' | 'register' }) {
  const registering = mode === 'register'
  const title = registering ? 'Register' : 'Sign in'
  const auth = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const from = location.state?.from
  const destination = typeof from === 'string' && /^\/(?![\\/])/.test(from) ? from : '/dashboard'
  const registered = location.state?.registered === true

  useEffect(() => { document.title = `${title} | AI Travel Planner` }, [title])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    setError('')
    const fields = new FormData(event.currentTarget)
    const credentials = { email: String(fields.get('email')).trim(), password: String(fields.get('password')) }
    const length = Array.from(credentials.password).length
    if (length < (registering ? 12 : 1) || length > 128) {
      setError(registering ? 'Use 12–128 characters for your password.' : 'Enter a password of up to 128 characters.')
      return
    }
    setBusy(true)
    try {
      if (registering) {
        await registerAccount(credentials)
        navigate('/login', { replace: true, state: { registered: true, from } })
      } else {
        await signIn(credentials)
      }
    } catch (failure) {
      setError(authMessage(failure, mode))
    } finally {
      setBusy(false)
    }
  }

  if (auth.status === 'signed-in') return <Navigate replace to={destination} />

  return (
    <div className="page">
      <header className="page-header"><h1 id="page-title" tabIndex={-1}>{title}</h1></header>
      {registered && !registering && <StatusPanel variant="success" title="Account created. Sign in to continue." />}
      {auth.status === 'guest' && auth.message && (
        <StatusPanel variant={auth.retryLogout ? 'error' : 'empty'} title={auth.message}>
          {auth.retryLogout && <button className="button button-outline" onClick={() => void signOut()}>Retry sign out</button>}
        </StatusPanel>
      )}
      {auth.status === 'error' && <StatusPanel variant="error" title={auth.message} />}
      {error && <StatusPanel variant="error" title={error} />}
      <form className="account-form" onSubmit={submit} aria-busy={busy}>
        <label htmlFor="account-email">Email address</label>
        <input id="account-email" name="email" type="email" autoComplete="email" maxLength={320} required />
        <label htmlFor="account-password">Password</label>
        <input id="account-password" name="password" type="password"
          autoComplete={registering ? 'new-password' : 'current-password'}
          aria-describedby={registering ? 'password-guidance' : undefined} required />
        {registering && <p id="password-guidance">Use 12–128 characters.</p>}
        <div className="button-row">
          <button className="button button-primary" disabled={busy || auth.status === 'loading'} type="submit">
            {busy ? (registering ? 'Creating account…' : 'Signing in…') : title}
          </button>
        </div>
        {busy && <span role="status">{registering ? 'Creating your account.' : 'Signing in.'}</span>}
        <Link to={registering ? '/login' : '/register'} state={{ from }}>
          {registering ? 'Already have an account? Sign in' : 'Create an account'}
        </Link>
      </form>
    </div>
  )
}
