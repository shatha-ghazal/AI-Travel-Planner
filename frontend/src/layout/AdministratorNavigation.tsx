import { NavigationLinks } from './Navigation'

export const administratorPages = [
  { path: '/admin', label: 'Admin dashboard' },
  { path: '/admin/users', label: 'Users' },
  { path: '/admin/destinations', label: 'Destinations and recommendations' },
  { path: '/admin/analytics', label: 'Analytics' },
  { path: '/admin/activity', label: 'System and audit activity' },
]

export function AdministratorNavigation({ onNavigate }: { onNavigate?: React.MouseEventHandler<HTMLAnchorElement> }) {
  return <NavigationLinks items={administratorPages} label="Administration" onNavigate={onNavigate} />
}
