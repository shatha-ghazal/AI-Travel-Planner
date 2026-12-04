import { useState } from 'react'
import type { Activity } from './tripApi'
import { useAttractionPhoto } from './useAttractionPhoto'

const usd = (amount: string) => `$${Number(amount).toFixed(2)} USD`

export function AttractionCard({ activity, travelers, accountId, destination, admissionPending, photoPaused }: {
  activity: Activity; travelers: number; accountId?: string; destination?: string
  admissionPending?: boolean; photoPaused?: boolean
}) {
  const [failedUrl, setFailedUrl] = useState('')
  const storedPhoto = activity.attraction?.photo
  const [failedStored, setFailedStored] = useState('')
  const excludeUrl = storedPhoto?.url === failedStored ? storedPhoto?.url : undefined
  const { element, result, pending } = useAttractionPhoto(storedPhoto && !excludeUrl ? undefined : accountId,
    destination, activity.title, photoPaused, excludeUrl)
  const photo = excludeUrl ? result?.photo : storedPhoto ?? result?.photo
  const admission = activity.attraction?.admission
  const verified = admission && admission.status !== 'unknown'
  const website = admission?.source_url ?? result?.website
  return (
    <div className="attraction-details" ref={element}>
      {photo && failedUrl !== photo.url ? (
        <figure>
          <img className="attraction-media" src={photo.url} alt={activity.title} loading="lazy" decoding="async" referrerPolicy="no-referrer"
            onError={() => {
              if (photo.url === storedPhoto?.url) setFailedStored(photo.url)
              else setFailedUrl(photo.url)
            }} />
          <figcaption>{photo.artist} · <a href={photo.source_url} target="_blank" rel="noreferrer">Wikimedia Commons</a>
            {' · '}<a href={photo.license_url} target="_blank" rel="noreferrer">{photo.license}</a></figcaption>
        </figure>
      ) : <p className="attraction-media attraction-placeholder">{pending ? 'Loading photograph…' : 'Photograph unavailable.'}</p>}
      <div className="attraction-copy">
        <strong>{activity.title}</strong>
        {activity.description && <p>{activity.description}</p>}
        {!verified ? <p>{admissionPending ? 'Checking entrance price…' : 'Entrance price not verified.'}</p> : <>
          <p><strong>{admission.status === 'free' ? 'Free — $0.00 USD per person'
            : admission.status === 'variable' ? 'Admission price varies'
              : admission.usd_per_person == null ? 'USD price unavailable'
                : `${admission.status === 'starting' ? 'From ' : ''}${usd(admission.usd_per_person)} per person`}</strong></p>
          {admission.usd_group_total != null && admission.group_travelers === travelers &&
            <p>{admission.status === 'starting' ? 'Group minimum' : 'Group entrance cost'} ({travelers}) · {usd(admission.usd_group_total)}</p>}
          <p>{admission.category} · Official admission checked {admission.verified_on}
            {admission.original_currency && ` · source currency ${admission.original_currency}`}</p>
          {admission.usd_rate?.source === 'ECB via Frankfurter' &&
            <p>USD conversion on {admission.usd_rate.converted_on} · ECB reference rate via Frankfurter ({admission.usd_rate.rate_date})</p>}
          {admission.usd_per_person == null && admission.original_amount != null && admission.original_currency &&
            <p>Official admission source lists {admission.original_currency} {admission.original_amount} per person.
              USD conversion is unavailable.</p>}
          {admission.status === 'fixed' && !admission.budget_rate &&
            <p>Admission conversion for the trip budget is unavailable.</p>}
          {admission.conditions && <p>{admission.conditions}</p>}
        </>}
        {website && <a href={website} target="_blank" rel="noreferrer">
          {verified ? 'Official admission information' : 'Official attraction website'}
        </a>}
      </div>
    </div>
  )
}
