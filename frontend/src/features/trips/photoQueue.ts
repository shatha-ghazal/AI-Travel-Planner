import type { PhotoLookupResult } from './tripApi'

type Listener = (result: PhotoLookupResult) => void
type Lookup = (signal: AbortSignal) => Promise<PhotoLookupResult>
type Job = { lookup: Lookup; listeners: Set<Listener>; controller: AbortController; retries: number; readyAt: number }

const jobs = new Map<string, Job>()
const cache = new Map<string, { result: PhotoLookupResult; expires: number }>()
let running = false
let nextStart = 0
let wake: ReturnType<typeof setTimeout> | undefined
const temporary = new Set(['busy', 'throttled', 'upstream_backoff'])
const maxAutomaticWaitSeconds = 10

async function drain() {
  if (running) return
  clearTimeout(wake)
  running = true
  try {
    while (jobs.size) {
      const now = Date.now()
      const entry = [...jobs].find(([, job]) => job.readyAt <= now)
      if (!entry || nextStart > now) {
        const earliest = Math.min(...[...jobs.values()].map(job => job.readyAt))
        wake = setTimeout(() => void drain(), Math.max(0, Math.max(earliest, nextStart) - now))
        break
      }
      const [key, job] = entry
      nextStart = Date.now() + 300
      let requeued = false
      try {
        const result = await job.lookup(job.controller.signal)
        if (job.controller.signal.aborted) continue
        const transient = !result.photo && temporary.has(result.outcome ?? '')
        const seconds = result.retryAfter
        if (transient && job.retries > 0 && seconds !== undefined && seconds >= 1 && seconds <= maxAutomaticWaitSeconds) {
          job.retries--
          job.readyAt = Date.now() + seconds * 1000
          requeued = true
          continue
        }
        const ttl = result.photo ? 30 * 60_000 : Math.max(15_000, transient ? (seconds ?? 0) * 1000 : 0)
        cache.set(key, { result, expires: Date.now() + ttl })
        if (cache.size > 256) cache.delete(cache.keys().next().value!)
        for (const listener of job.listeners) listener(result)
      } catch {
        if (!job.controller.signal.aborted) {
          for (const listener of job.listeners) listener({ photo: null, website: null })
        }
      } finally {
        if (!requeued && jobs.get(key) === job) jobs.delete(key)
      }
    }
  } finally {
    running = false
  }
}

export function requestPhoto(key: string, lookup: Lookup, listener: Listener, allowRetry = true) {
  const hit = cache.get(key)
  if (hit && hit.expires > Date.now()) {
    listener(hit.result)
    return () => {}
  }
  cache.delete(key)
  const job = jobs.get(key) ?? { lookup, listeners: new Set<Listener>(), controller: new AbortController(), retries: Number(allowRetry), readyAt: 0 }
  job.listeners.add(listener)
  jobs.set(key, job)
  void drain()
  return () => {
    job.listeners.delete(listener)
    if (!job.listeners.size && jobs.get(key) === job) {
      jobs.delete(key)
      job.controller.abort()
      void drain()
    }
  }
}
