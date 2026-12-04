import { useEffect, useRef } from 'react'
import { BrowserRouter, Link, Outlet, Route, Routes, useLocation } from 'react-router'
import { PlaceholderPage } from './components/PlaceholderPage'
import { PublicLayout, WorkspaceLayout } from './layout/Layouts'
import { AssistantPage } from './features/assistant/AssistantPage'
import { AccountPage } from './features/auth/AccountPage'
import { AdminUsersPage } from './features/admin/AdminUsersPage'
import { AdminAnalyticsPage } from './features/admin/AdminAnalyticsPage'
import { AdminActivityPage } from './features/admin/AdminActivityPage'
import { AdminDashboardPage } from './features/admin/AdminDashboardPage'
import { AdminDestinationsPage } from './features/admin/AdminDestinationsPage'
import { AdministratorGate, WorkspaceGate } from './features/auth/RouteGuards'
import { ProfilePage } from './features/profile/ProfilePage'
import { PlannerPage } from './features/planner/PlannerPage'
import { TripPage } from './features/trips/TripPage'
import { TripsPage } from './features/trips/TripsPage'
import { DashboardPage } from './features/dashboard/DashboardPage'

function RouteFrame() {
  const { pathname, search } = useLocation()
  const route = pathname + search
  const previousPath = useRef(route)

  useEffect(() => {
    if (previousPath.current === route) return
    previousPath.current = route
    window.scrollTo(0, 0)
    document.getElementById('page-title')?.focus({ preventScroll: true })
  }, [route])

  return (
    <>
      <a className="skip-link" href="#main-content">Skip to main content</a>
      <Outlet />
    </>
  )
}

export function AppRouter() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<RouteFrame />}>
          <Route element={<WorkspaceGate />}>
            <Route element={<WorkspaceLayout />}>
              <Route index element={<DashboardPage />} />
              <Route path="/dashboard" element={<DashboardPage />} />
              <Route path="/profile" element={<ProfilePage />} />
              <Route path="/planner" element={<PlannerPage />} />
              <Route path="/trips" element={<TripsPage />} />
              <Route path="/trips/:tripId" element={<TripPage />} />
              <Route path="/assistant" element={<AssistantPage />} />
              <Route element={<AdministratorGate />}>
                <Route path="/admin" element={<AdminDashboardPage />} />
                <Route path="/admin/users" element={<AdminUsersPage />} />
                <Route path="/admin/destinations" element={<AdminDestinationsPage />} />
                <Route path="/admin/analytics" element={<AdminAnalyticsPage />} />
                <Route path="/admin/activity" element={<AdminActivityPage />} />
              </Route>
            </Route>
          </Route>
          <Route element={<PublicLayout />}>
            <Route path="/login" element={<AccountPage key="login" mode="login" />} />
            <Route path="/register" element={<AccountPage key="register" mode="register" />} />
            <Route path="*" element={
              <PlaceholderPage title="Page not found" description="Check the address or return to your dashboard." unavailable>
                <Link className="button button-primary" to="/dashboard">Return to dashboard</Link>
              </PlaceholderPage>
            } />
          </Route>
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
