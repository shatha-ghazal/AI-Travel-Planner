export interface NavigationItem {
  path: string
  label: string
}

export const workspacePages = [
  { path: '/dashboard', label: 'Dashboard', description: 'Your saved trips, upcoming departures, and budget summaries will appear here.' },
  { path: '/planner', label: 'Trip planner', description: 'Plan a trip around your destination, travel dates, interests, and budget.' },
  { path: '/trips', label: 'My trips', description: 'Revisit saved itineraries and manage upcoming trips.' },
  { path: '/assistant', label: 'Travel assistant', description: 'Ask travel questions and review proposed changes to your itineraries.' },
  { path: '/profile', label: 'Profile', description: 'Manage your account details and travel preferences.' },
]

export const accountPages = [
  { path: '/login', label: 'Sign in', description: 'Sign in with your AI Travel Planner account.' },
  { path: '/register', label: 'Register', description: 'Create an AI Travel Planner account.' },
]
