import { useEffect, useRef, useState } from 'react'
import { requestPhoto } from './photoQueue'
import { tripApi, type PhotoLookupResult } from './tripApi'

const genericTitles = new Set([
  'explore a local neighborhood', 'visit a local attraction', 'explore a museum',
  'walk around the city', 'visit a public park',
])
const lookupText = (text: string) => text.normalize('NFC').trim().replace(/\s+/g, ' ').toLowerCase()

export function useAttractionPhoto(
  accountId: string | undefined, destination: string | undefined, title: string, paused = false, excludeUrl?: string,
) {
  const element = useRef<HTMLDivElement>(null)
  const key = JSON.stringify([accountId, destination && lookupText(destination), lookupText(title), excludeUrl])
  const recovery = useRef<string>(undefined)
  const [loaded, setLoaded] = useState<{ key: string; result?: PhotoLookupResult }>()

  useEffect(() => {
    const target = element.current
    if (!accountId || !destination || !lookupText(title) || genericTitles.has(lookupText(title))
        || paused || !target || !window.IntersectionObserver) return
    let stop: (() => void) | undefined
    let timer: number | undefined
    const cancel = () => {
      window.clearTimeout(timer)
      if (stop) {
        stop()
        stop = undefined
        setLoaded(current => current?.key === key && !current.result ? undefined : current)
      }
    }
    const observer = new IntersectionObserver(([entry]) => {
      cancel()
      if (entry?.isIntersecting) {
        timer = window.setTimeout(() => {
          if (excludeUrl && recovery.current === key) return
          if (excludeUrl) recovery.current = key
          setLoaded(current => current?.key === key ? current : { key })
          stop = requestPhoto(key, signal => tripApi.photo(accountId, destination, title, signal, excludeUrl),
            result => setLoaded({ key, result }), !excludeUrl)
        }, 350)
      }
    })
    observer.observe(target)
    return () => {
      observer.disconnect()
      cancel()
    }
  }, [accountId, destination, key, title, paused, excludeUrl])

  return {
    element, result: loaded?.key === key ? loaded.result : undefined,
    pending: !paused && loaded?.key === key && !loaded.result,
  }
}
