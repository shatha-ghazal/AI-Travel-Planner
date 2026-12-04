import { useEffect, useState } from 'react'
import { StatusPanel } from '../../components/StatusPanel'
import { listDestinations, type Destination, type Page } from '../admin/adminApi'
import { CatalogPagination } from '../admin/CatalogPagination'
import '../../styles/admin.css'

export function DestinationRecommendations({ accountId, onSelect }: {
  accountId: string; onSelect: (name: string) => void
}) {
  const [offset, setOffset] = useState(0)
  const [version, setVersion] = useState(0)
  const [page, setPage] = useState<Page<Destination>>()
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    setPage(undefined)
    setFailed(false)
    listDestinations(accountId, offset, false, controller.signal).then(
      result => { if (!controller.signal.aborted) setPage(result) },
      () => { if (!controller.signal.aborted) setFailed(true) },
    )
    return () => controller.abort()
  }, [accountId, offset, version])

  if (page && !page.items.length && offset === 0) return null
  return (
    <details className="destination-recommendations">
      <summary>Destination recommendations</summary>
      <p>Verify travel suggestions independently. You can also type any destination.</p>
      {failed ? <StatusPanel variant="error" title="Recommendations could not be loaded.">
        <button className="button button-outline" onClick={() => setVersion(current => current + 1)}>Retry recommendations</button>
      </StatusPanel> : !page ? <StatusPanel variant="loading" title="Loading recommendations…" /> : <>
        <ul className="admin-records" aria-label="Recommended destinations">{page.items.map(destination => (
          <li className="admin-record" key={destination.id}>
            <div><strong>{destination.name}</strong><p>{destination.recommendation}</p></div>
            <button type="button" className="button button-outline" onClick={() => onSelect(destination.name)}>
              Use {destination.name}
            </button>
          </li>
        ))}</ul>
        <CatalogPagination offset={offset} hasMore={page.has_more} disabled={false} setOffset={setOffset} />
      </>}
    </details>
  )
}
