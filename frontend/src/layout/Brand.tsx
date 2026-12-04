import { Link } from 'react-router'

export function Brand() {
  return (
    <Link className="brand" to="/">
      <span className="brand-mark" aria-hidden="true" />
      AI Travel Planner
    </Link>
  )
}
