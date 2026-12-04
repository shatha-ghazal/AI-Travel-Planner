import type { MouseEventHandler } from 'react'
import { signOut, useAuth } from '../features/auth/session'
import { AdministratorNavigation } from './AdministratorNavigation'
import { WorkspaceNavigation } from './Navigation'

export function SignedInNavigation({ onNavigate }: { onNavigate?: MouseEventHandler<HTMLAnchorElement> }) {
  const auth = useAuth()
  if (auth.status !== 'signed-in') return null
  return (
    <>
      <WorkspaceNavigation onNavigate={onNavigate} />
      {auth.account.role === 'admin' && <AdministratorNavigation onNavigate={onNavigate} />}
      <div className="sidebar-account">
        <span>{auth.account.email}</span>
        <button type="button" className="button button-outline" onClick={() => void signOut()}>Sign out</button>
      </div>
    </>
  )
}
