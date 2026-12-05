const staleInterception = /\bInvalid InterceptionId\b/
const closedTarget = /Target page, context or browser has been closed|Target closed|Session closed\./

export function trackBrowserInterception(session, origin) {
  const handled = new Set()
  const pending = new Set()
  const failures = []
  let closing = false
  let blockedRequests = 0

  function requestCanceled({ requestId, canceled }) {
    if (!canceled) return
    for (const operation of [...pending, ...failures]) {
      if (operation.networkId === requestId) operation.canceled = true
    }
  }

  function requestPaused({ requestId, request, networkId }) {
    if (handled.has(requestId)) return
    handled.add(requestId)
    const operation = { networkId, allowed: false, canceled: false }
    pending.add(operation)
    operation.done = (async () => {
      try {
        const url = new URL(request.url)
        operation.allowed = url.origin === origin || ['data:', 'about:'].includes(url.protocol)
        if (operation.allowed) {
          await session.send('Fetch.continueRequest', { requestId })
        } else {
          blockedRequests++
          await session.send('Fetch.failRequest', { requestId, errorReason: 'BlockedByClient' })
        }
      } catch (error) {
        operation.error = error
        operation.failedDuringClose = closing
        failures.push(operation)
      } finally {
        pending.delete(operation)
      }
    })()
  }

  session.on('Network.loadingFailed', requestCanceled)
  session.on('Fetch.requestPaused', requestPaused)

  return {
    get blockedRequests() { return blockedRequests },
    async closeTarget(close) {
      closing = true
      // Keep intercepting requests until the target has actually closed.
      await close()
      session.off('Fetch.requestPaused', requestPaused)
      session.off('Network.loadingFailed', requestCanceled)
      await Promise.all([...pending].map(operation => operation.done))
      const unexpected = failures.filter(operation => {
        if (!operation.allowed) return true
        const message = String(operation.error?.message ?? '')
        const stale = staleInterception.test(message)
        return !((stale && operation.canceled)
          || (operation.failedDuringClose && (stale || closedTarget.test(message))))
      })
      if (unexpected.length) {
        throw new AggregateError(unexpected.map(operation => operation.error),
          'Unexpected browser request interception failure')
      }
    },
  }
}
