import type { ReactNode } from 'react'

type StatusVariant = 'loading' | 'empty' | 'error' | 'success'

interface StatusPanelProps {
  variant: StatusVariant
  title: string
  children?: ReactNode
}

const roles = { loading: 'status', empty: undefined, error: 'alert', success: 'status' } as const

export function StatusPanel({ variant, title, children }: StatusPanelProps) {
  return (
    <div className={`status-panel status-panel--${variant}`} role={roles[variant]}>
      <p className="status-title">
        {variant === 'loading' && <span className="loading-indicator" aria-hidden="true" />}
        {title}
      </p>
      {children && <div className="status-detail">{children}</div>}
    </div>
  )
}
