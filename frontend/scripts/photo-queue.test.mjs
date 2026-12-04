import assert from 'node:assert/strict'
import test from 'node:test'
import { requestPhoto } from '../src/features/trips/photoQueue.ts'

test('serializes visible work, coalesces subscribers, caches success, and cancels obsolete work', async () => {
  const result = { photo: { url: 'fixture' }, website: null }
  const active = Promise.withResolvers()
  const calls = []
  const received = []
  let signal
  const cancelActive = requestPhoto('old title', async current => {
    signal = current
    calls.push('old title')
    return active.promise
  }, () => assert.fail('cancelled response reached a listener'))

  // A rapid scroll past 30 itinerary days can queue and then cancel off-screen work.
  for (let index = 0; index < 90; index++) {
    const cancel = requestPhoto(`offscreen-${index}`, async () => {
      calls.push('offscreen')
      return result
    }, () => assert.fail('off-screen lookup completed'))
    cancel()
  }

  const visible = Promise.withResolvers()
  requestPhoto('updated title', async () => {
    calls.push('updated title')
    return result
  }, data => { received.push(data) })
  requestPhoto('updated title', async () => {
    calls.push('duplicate')
    return result
  }, data => { received.push(data); visible.resolve() })
  cancelActive()
  assert.equal(signal.aborted, true)
  assert.deepEqual(calls, ['old title'])
  active.resolve(result)
  await visible.promise

  requestPhoto('updated title', async () => {
    calls.push('cache miss')
    return result
  }, data => { received.push(data) })
  assert.deepEqual(calls, ['old title', 'updated title'])
  assert.deepEqual(received, [result, result, result])
})

test('completes missing lookups, deduplicates short-lived misses, and lets failures recover', async () => {
  const missing = { photo: null, website: null }
  const first = Promise.withResolvers()
  const second = Promise.withResolvers()
  let calls = 0
  requestPhoto('no photo', async () => { calls++; return missing }, first.resolve)
  assert.deepEqual(await first.promise, missing)
  requestPhoto('no photo', async () => { calls++; return missing }, second.resolve)
  assert.deepEqual(await second.promise, missing)
  assert.equal(calls, 1)

  const failure = Promise.withResolvers()
  requestPhoto('intermittent', async () => { throw Error('fixture failure') }, failure.resolve)
  assert.deepEqual(await failure.promise, missing)
  const recovered = Promise.withResolvers()
  const available = { photo: { url: 'fixture' }, website: null }
  requestPhoto('intermittent', async () => available, recovered.resolve)
  assert.deepEqual(await recovered.promise, available)
})

test('retries one temporary result without blocking other cards and respects a longer backoff', async () => {
  const attempts = []
  const done = Promise.withResolvers()
  const other = Promise.withResolvers()
  const busy = { photo: null, website: null, outcome: 'busy', retryAfter: 1 }
  requestPhoto('temporary card', async () => {
    attempts.push('temporary')
    return busy
  }, done.resolve)
  requestPhoto('other visible card', async () => {
    attempts.push('other')
    return { photo: null, website: null, outcome: 'unavailable' }
  }, other.resolve)
  await other.promise
  assert.deepEqual(attempts, ['temporary', 'other'])
  assert.deepEqual(await done.promise, busy)
  assert.deepEqual(attempts, ['temporary', 'other', 'temporary'])
  for (const [key, retryAfter, allowRetry] of [['long backoff', 60, true], ['stored URL recovery', 1, false]]) {
    const settled = Promise.withResolvers()
    let count = 0
    requestPhoto(key, async () => { count++; return { ...busy, outcome: 'upstream_backoff', retryAfter } },
      settled.resolve, allowRetry)
    assert.equal((await settled.promise).retryAfter, retryAfter)
    assert.equal(count, 1)
  }
})
