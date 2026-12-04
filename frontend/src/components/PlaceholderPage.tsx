import { useEffect, type ReactNode } from 'react'
import { StatusPanel } from './StatusPanel'

interface PlaceholderPageProps {
  title: string
  description: string
  unavailable?: boolean
  children?: ReactNode
}

export function PlaceholderPage({ title, description, unavailable, children }: PlaceholderPageProps) {
  useEffect(() => {
    document.title = title === 'AI Travel Planner' ? title : `${title} | AI Travel Planner`
  }, [title])

  return (
    <div className="page">
      <header className="page-header">
        <h1 id="page-title" tabIndex={-1}>{title}</h1>
        <p>{description}</p>
      </header>
      <StatusPanel variant="empty" title={unavailable ? 'Page unavailable' : 'Coming soon'}>
        {children}
      </StatusPanel>
    </div>
  )
}
