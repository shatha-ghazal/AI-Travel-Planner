import { useEffect, useState, type FormEvent } from 'react'
import { StatusPanel } from '../../components/StatusPanel'
import { authenticatedRequest, authMessage, useAuth } from '../auth/session'
import { currencies, getProfile, type Profile } from './profileApi'
const preferences = [
  { name: 'interests', label: 'Travel interests', limit: 500 },
  { name: 'lodging', label: 'Lodging preferences', limit: 200 },
  { name: 'transportation', label: 'Transportation preferences', limit: 200 },
] as const

export function ProfilePage() {
  const auth = useAuth()
  return auth.status === 'signed-in'
    ? <PersonalProfile key={auth.account.id} accountId={auth.account.id} email={auth.account.email} />
    : null
}

function PersonalProfile({ accountId, email }: { accountId: string; email: string }) {
  const [profile, setProfile] = useState<Profile | null>(null)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => { document.title = 'Profile | AI Travel Planner' }, [])
  useEffect(() => {
    let current = true
    getProfile(accountId).then(
      result => { if (current) setProfile(result) },
      failure => { if (current) setError(authMessage(failure, 'profile')) },
    )
    return () => { current = false }
  }, [accountId, attempt])

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const data: Record<string, FormDataEntryValue> = {}
    new FormData(event.currentTarget).forEach((value, key) => { data[key] = value })
    setBusy(true)
    setError('')
    setSaved(false)
    try {
      setProfile(await authenticatedRequest<Profile>(accountId, '/profile', {
        method: 'PATCH', body: JSON.stringify(data),
      }))
      setSaved(true)
    } catch (failure) {
      setError(authMessage(failure, 'profile'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="page">
      <header className="page-header">
        <h1 id="page-title" tabIndex={-1}>Profile</h1>
        <p>{email}</p>
      </header>
      {error && <StatusPanel variant="error" title={error}>
        {!profile && <button className="button button-outline" onClick={() => { setError(''); setAttempt(attempt + 1) }}>Retry</button>}
      </StatusPanel>}
      {saved && <StatusPanel variant="success" title="Profile saved." />}
      {!profile && !error && <StatusPanel variant="loading" title="Loading your profile…" />}
      {profile && (
        <form className="account-form" onSubmit={save} aria-busy={busy}>
          <fieldset disabled={busy}>
            <legend>Personal details and travel preferences</legend>
            <label htmlFor="profile-name">Name</label>
            <input id="profile-name" name="name" autoComplete="name" value={profile.name ?? ''} maxLength={100}
              onChange={event => { setSaved(false); setProfile({ ...profile, name: event.target.value }) }} />
            <label htmlFor="profile-currency">Preferred currency</label>
            <select id="profile-currency" name="currency" value={profile.currency ?? ''}
              onChange={event => { setSaved(false); setProfile({ ...profile, currency: event.target.value }) }}>
              <option value="">No preference</option>
              {currencies.map(currency => <option key={currency} value={currency}>{currency}</option>)}
            </select>
            {preferences.map(({ name, label, limit }) => (
              <div className="form-field" key={name}>
                <label htmlFor={`profile-${name}`}>{label}</label>
                <textarea id={`profile-${name}`} name={name} value={profile[name] ?? ''} maxLength={limit}
                  rows={2} onChange={event => { setSaved(false); setProfile({ ...profile, [name]: event.target.value }) }} />
              </div>
            ))}
            <div className="button-row">
              <button className="button button-primary" type="submit">{busy ? 'Saving…' : 'Save profile'}</button>
            </div>
          </fieldset>
        </form>
      )}
    </div>
  )
}
