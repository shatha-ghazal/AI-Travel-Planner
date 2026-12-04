import { Link, useLocation } from 'react-router'
import { workspacePages, type NavigationItem } from './pageLinks'

interface NavigationLinksProps {
  items: readonly NavigationItem[]
  label: string
  onNavigate?: React.MouseEventHandler<HTMLAnchorElement>
}

export function NavigationLinks({ items, label, onNavigate }: NavigationLinksProps) {
  const { pathname } = useLocation()
  const currentPath = pathname === '/' ? '/dashboard' : pathname.replace(/\/+$/, '')

  return (
    <nav className="navigation" aria-label={label}>
      <ul>
        {items.map(({ path, label }) => (
          <li key={path}>
            <Link to={path} aria-current={currentPath === path ? 'page' : undefined} onClick={onNavigate}>
              {label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  )
}

export function WorkspaceNavigation({ onNavigate }: Pick<NavigationLinksProps, 'onNavigate'>) {
  return <NavigationLinks items={workspacePages} label="Workspace" onNavigate={onNavigate} />
}
