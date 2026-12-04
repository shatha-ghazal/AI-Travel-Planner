import { Outlet } from 'react-router'
import { Brand } from './Brand'
import { MobileDrawer } from './MobileDrawer'
import { NavigationLinks } from './Navigation'
import { SignedInNavigation } from './SignedInNavigation'
import { accountPages } from './pageLinks'

export function WorkspaceLayout() {
  return (
    <div className="workspace-layout">
      <aside className="sidebar" aria-label="Sidebar">
        <Brand />
        <SignedInNavigation />
      </aside>
      <div className="workspace-body">
        <MobileDrawer />
        <main id="main-content" tabIndex={-1} className="workspace-main">
          <Outlet />
        </main>
      </div>
    </div>
  )
}

export function PublicLayout() {
  return (
    <>
      <header className="public-header">
        <Brand />
        <NavigationLinks items={accountPages} label="Account" />
      </header>
      <main id="main-content" tabIndex={-1} className="public-main">
        <Outlet />
      </main>
    </>
  )
}
