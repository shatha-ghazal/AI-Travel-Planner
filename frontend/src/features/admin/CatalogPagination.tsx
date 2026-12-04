import { pageSize } from './adminApi'

export function CatalogPagination({ offset, hasMore, disabled, setOffset }: {
  offset: number; hasMore: boolean; disabled: boolean; setOffset: (value: number) => void
}) {
  if (!offset && !hasMore) return null
  return (
    <nav className="button-row" aria-label="Pagination">
      <button className="button button-outline" type="button" disabled={disabled || offset === 0}
        onClick={() => setOffset(offset - pageSize)}>Previous page</button>
      <button className="button button-outline" type="button" disabled={disabled || !hasMore}
        onClick={() => setOffset(offset + pageSize)}>Next page</button>
    </nav>
  )
}
