import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/inter/wght.css'
import { AppRouter } from './router'
import { initializeSession } from './features/auth/session'
import './styles/theme.css'
import './styles/layout.css'
import './styles/trips.css'

initializeSession()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AppRouter />
  </StrictMode>,
)
