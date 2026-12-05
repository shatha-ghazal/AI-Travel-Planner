import assert from 'node:assert/strict'
import { EventEmitter } from 'node:events'
import test from 'node:test'
import { trackBrowserInterception } from './browser-interception.mjs'

const origin = 'http://127.0.0.1:5184'
const invalidId = () => new Error('Protocol error (Fetch.continueRequest): Invalid InterceptionId.')

function fixture(send) {
  const session = new EventEmitter()
  session.send = send
  const tracker = trackBrowserInterception(session, origin)
  const pause = (url = origin) => session.emit('Fetch.requestPaused', {
    requestId: 'fetch-1', networkId: 'network-1', request: { url },
  })
  return { session, tracker, pause }
}

test('continues a paused request only once, including duplicate delivery during navigation', async () => {
  const command = Promise.withResolvers()
  const calls = []
  const { tracker, pause } = fixture((method, params) => {
    calls.push([method, params])
    return command.promise
  })
  pause()
  pause()
  command.resolve()
  await tracker.closeTarget(async () => { pause() })
  assert.deepEqual(calls, [['Fetch.continueRequest', { requestId: 'fetch-1' }]])
})

test('accepts a stale allowed ID only with the matching canceled network request', async () => {
  for (const [networkId, canceled, cancellationFirst, expectedFailure] of [
    ['network-1', true, true, false],
    ['network-1', true, false, false],
    ['network-other', true, false, true],
    ['network-1', false, false, true],
  ]) {
    const command = Promise.withResolvers()
    const { session, tracker, pause } = fixture(() => command.promise)
    pause()
    const notifyCancellation = () => session.emit('Network.loadingFailed', { requestId: networkId, canceled })
    if (cancellationFirst) notifyCancellation()
    command.reject(invalidId())
    await Promise.resolve()
    if (!cancellationFirst) notifyCancellation()
    const finish = tracker.closeTarget(async () => {})
    if (expectedFailure) await assert.rejects(finish, AggregateError)
    else await finish
  }
})

test('preserves interception through close and waits for an outstanding continuation', async () => {
  const command = Promise.withResolvers()
  const { session, tracker, pause } = fixture(() => command.promise)
  pause()
  let finished = false
  const finish = tracker.closeTarget(async () => {
    assert.equal(session.listenerCount('Fetch.requestPaused'), 1)
  }).then(() => { finished = true })
  await Promise.resolve()
  assert.equal(session.listenerCount('Fetch.requestPaused'), 0)
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(finished, false)
  command.reject(invalidId())
  await finish
})

test('blocks external requests and surfaces failed blocking even at teardown', async () => {
  const command = Promise.withResolvers()
  const calls = []
  const { tracker, pause } = fixture((method, params) => {
    calls.push([method, params])
    return command.promise
  })
  await assert.rejects(tracker.closeTarget(async () => {
    pause('https://external.invalid')
    command.reject(new Error('Protocol error (Fetch.failRequest): Invalid InterceptionId.'))
  }), AggregateError)
  assert.equal(tracker.blockedRequests, 1)
  assert.deepEqual(calls, [['Fetch.failRequest', { requestId: 'fetch-1', errorReason: 'BlockedByClient' }]])
})

test('unexpected protocol failures remain fatal during controlled teardown', async () => {
  const { tracker, pause } = fixture(async () => { throw new Error('Unexpected protocol failure') })
  await assert.rejects(tracker.closeTarget(async () => { pause() }), AggregateError)
})
