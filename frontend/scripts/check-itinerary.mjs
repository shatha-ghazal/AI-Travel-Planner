import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { mkdir, readFile, readdir, rmdir, unlink } from 'node:fs/promises'
import { createServer } from 'node:http'
import { resolve } from 'node:path'
import { setTimeout as wait } from 'node:timers/promises'

const base = 'http://127.0.0.1:5184'
const api = 'http://127.0.0.1:8004'
const debuggerURL = 'http://127.0.0.1:9226'
const mime = { js: 'text/javascript', css: 'text/css', html: 'text/html', svg: 'image/svg+xml' }
let generateCount = 0, createCount = 0, failNextGeneration = 0, conflictNextSave = false, interceptedConflict = false
let assistantCount = 0, failNextAssistant = false
let pdfCount = 0, failNextPdf = false
let overviewRequests = 0, recentRequests = 0
let failNextOverview = false, failNextRecent = false, emptyNextRecent = false
let fixtureAuthorization
let photoGate, admissionGate, generationGate
let mockManualPhotos = false
let gothicPhotoRequests = 0
let brokenPhotoTripId, storedPhotoRecoveries = 0
const brokenPhotoUrl = 'data:image/png;base64,broken'
let blockedRequests = 0

function responseGate() {
  let release
  const held = new Promise(resolve => { release = resolve })
  return {
    entered: false,
    finished: false,
    release,
    async hold(response) {
      this.entered = true
      const closed = new Promise(resolve => response.once('close', () => {
        this.finished = true
        resolve()
      }))
      await Promise.race([held, closed])
    },
  }
}
const fixturePhoto = {
  url: 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7',
  artist: 'Offline museum photographer', source_url: 'https://commons.wikimedia.org/wiki/File:Fixture.jpg',
  license: 'CC BY-SA 4.0', license_url: 'https://creativecommons.org/licenses/by-sa/4.0/',
}
const server = createServer(async (req, res) => {
  try {
    const pathname = new URL(req.url, base).pathname
    const query = new URL(req.url, base).searchParams
    if (!pathname.startsWith('/api/')) {
      const file = pathname.startsWith('/assets/') ? pathname.slice(1) : 'index.html'
      res.writeHead(200, { 'content-type': mime[file.split('.').at(-1)] ?? 'application/octet-stream' })
      res.end(await readFile(resolve('dist', file)))
      return
    }
    const headers = Object.fromEntries(['content-type', 'authorization', 'cookie', 'origin']
      .filter(key => req.headers[key]).map(key => [key, req.headers[key]]))
    if (headers.authorization) fixtureAuthorization = headers.authorization
    const body = ['GET', 'HEAD'].includes(req.method) ? undefined : Buffer.concat(await Array.fromAsync(req))
    const init = { method: req.method, headers, body }
    if (pathname.startsWith('/api/v1/trips/') && pathname.endsWith('/pdf')) {
      pdfCount++
      if (failNextPdf) {
        failNextPdf = false
        res.writeHead(503, { 'content-type': 'application/json' })
        res.end(JSON.stringify({ detail: 'Offline PDF failure' }))
        return
      }
    }
    if (pathname === '/api/v1/admin/analytics' && query.get('months') === '1') {
      overviewRequests++
      if (failNextOverview) {
        failNextOverview = false
        res.writeHead(503, { 'content-type': 'application/json' })
        res.end(JSON.stringify({ detail: 'Offline overview failure' }))
        return
      }
    }
    if (pathname === '/api/v1/admin/activity' && query.get('limit') === '5') {
      recentRequests++
      if (failNextRecent || emptyNextRecent) {
        const status = failNextRecent ? 503 : 200
        failNextRecent = false
        emptyNextRecent = false
        res.writeHead(status, { 'content-type': 'application/json' })
        res.end(JSON.stringify(status === 200 ? { items: [], has_more: false } : { detail: 'Offline activity failure' }))
        return
      }
    }
    if (pathname === '/api/v1/trips/attraction-photo') {
      const { destination, title, exclude_url: excluded } = JSON.parse(body)
      if (destination === 'Barcelona, Spain' && title === 'Gothic Quarter') {
        gothicPhotoRequests++
        if (gothicPhotoRequests === 1) {
          res.writeHead(200, { 'content-type': 'application/json', 'X-Photo-Outcome': 'busy', 'Retry-After': '1' })
          res.end(JSON.stringify({ photo: null, website: null }))
          return
        }
        if (excluded === brokenPhotoUrl) storedPhotoRecoveries++
        res.writeHead(200, { 'content-type': 'application/json' })
        res.end(JSON.stringify({
          photo: { ...fixturePhoto, artist: 'C messier',
            source_url: 'https://commons.wikimedia.org/wiki/File:Palau_Reial_Major_2574.jpg' },
          website: null,
        }))
        return
      }
      const museum = title === 'Acropolis Museum' || title === 'Acropolis Museum!'
      if (museum && photoGate) {
        const gate = photoGate
        photoGate = undefined
        await gate.hold(res)
        if (res.destroyed) return
      }
      res.writeHead(200, { 'content-type': 'application/json' })
      res.end(JSON.stringify({ photo: destination === 'Kyoto' || (mockManualPhotos && museum) ? fixturePhoto : null, website: null }))
      return
    }
    if (pathname === '/api/v1/trips/attraction-preview' && admissionGate &&
        body.toString().includes('"title":"Acropolis Museum"')) {
      const gate = admissionGate
      admissionGate = undefined
      await gate.hold(res)
      if (res.destroyed) return
    }
    if (pathname === '/api/v1/trips' && req.method === 'POST') createCount++
    if (pathname.startsWith('/api/v1/assistant/threads/') && pathname.endsWith('/messages') && req.method === 'POST') {
      assistantCount++
      if (failNextAssistant) {
        failNextAssistant = false
        res.writeHead(504, { 'content-type': 'application/json' })
        res.end(JSON.stringify({ detail: 'Fixture assistant timeout' }))
        return
      }
    }
    if (pathname === '/api/v1/ai/itineraries') {
      generateCount++
      if (generationGate) {
        const gate = generationGate
        generationGate = undefined
        await gate.hold(res)
        if (res.destroyed) return
      }
      if (failNextGeneration) {
        res.writeHead(failNextGeneration, { 'content-type': 'application/json' })
        failNextGeneration = 0
        res.end(JSON.stringify({ detail: 'Fixture provider failure' }))
        return
      }
    }
    if (conflictNextSave && req.method === 'PUT' && pathname.startsWith('/api/v1/trips/')) {
      conflictNextSave = false
      const update = JSON.parse(body)
      update.itinerary.days[0].morning[0].title = 'Concurrent saved activity'
      const advanced = await fetch(api + req.url, { ...init, body: JSON.stringify(update) })
      interceptedConflict = advanced.status === 200
    }
    const result = await fetch(api + req.url, init)
    const responseHeaders = { 'content-type': result.headers.get('content-type') ?? 'application/json' }
    const disposition = result.headers.get('content-disposition')
    if (disposition) responseHeaders['content-disposition'] = disposition
    if (result.headers.getSetCookie().length) responseHeaders['set-cookie'] = result.headers.getSetCookie()
    if (brokenPhotoTripId && req.method === 'GET' && pathname === '/api/v1/trips/' + brokenPhotoTripId && result.ok) {
      const trip = await result.json()
      trip.itinerary.days[0].morning[0].attraction = {
        photo: { ...fixturePhoto, url: brokenPhotoUrl }, admission: { status: 'unknown' },
      }
      res.writeHead(result.status, responseHeaders)
      res.end(JSON.stringify(trip))
      return
    }
    res.writeHead(result.status, responseHeaders)
    res.end(Buffer.from(await result.arrayBuffer()))
  } catch {
    if (!res.headersSent) res.writeHead(500)
    res.end()
  }
})

let edge, socket
async function until(condition, label) {
  for (let i = 0; i < 100; i++) {
    try { if (await condition()) return } catch {}
    await wait(100)
  }
  throw Error('Timed out waiting for ' + label)
}
let id = 0
const pending = new Map()
function send(method, params = {}) {
  const messageId = ++id
  return new Promise((resolve, reject) => {
    pending.set(messageId, { resolve, reject })
    socket.send(JSON.stringify({ id: messageId, method, params }))
  })
}
async function evaluate(expression) {
  const value = await send('Runtime.evaluate', { expression, returnByValue: true })
  if (value.exceptionDetails) throw Error('Browser action failed')
  return value.result.value
}
const label = (name) => '[...document.querySelectorAll("button")].find(b=>b.textContent.trim()===' + JSON.stringify(name) + ')'
const click = name => evaluate(label(name) + '.click()')
const has = value => evaluate('document.body.innerText.includes(' + JSON.stringify(value) + ')')
const visible = value => until(() => has(value), value)
function input(id, value) {
  return evaluate(`(() => {
    const e=document.getElementById(${JSON.stringify(id)})
    const setter=Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e),'value').set
    setter.call(e,${JSON.stringify(value)})
    e.dispatchEvent(new Event(e.tagName==='SELECT'?'change':'input',{bubbles:true}))
  })()`)
}
async function key(key) {
  const code = key === 'Tab' ? 9 : 13
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key, code: key, windowsVirtualKeyCode: code, ...(key === 'Enter' && { text: '\r' }) })
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key, code: key, windowsVirtualKeyCode: code })
}
async function resize(width, height) {
  await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: width < 500 })
  await until(() => evaluate('innerWidth===' + width + ' && document.documentElement.scrollWidth===document.documentElement.clientWidth'), 'no horizontal overflow at ' + width)
}

try {
  await new Promise((resolve, reject) => server.listen(5184, '127.0.0.1', resolve).on('error', reject))
  await until(async () => {
    const response = await fetch(api + '/__itinerary_browser_fixture')
    return response.ok && (await response.json()).fixture === 'itinerary-browser-test'
  }, 'disposable-schema fixture')
  assert.equal(await fetch(debuggerURL + '/json/list').then(() => true, () => false), false,
    'Port 9226 must be free before launching the isolated Edge browser')
  const edgePath = process.env.EDGE_BINARY ?? 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
  edge = spawn(edgePath, [
    '--headless=new', '--no-first-run', '--disable-background-networking', '--no-proxy-server',
    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
    '--remote-debugging-port=9226', '--user-data-dir=' + resolve('node_modules', '.task11-edge'), 'about:blank',
  ], { windowsHide: true, stdio: 'ignore' })
  await until(async () => (await fetch(debuggerURL + '/json/list')).ok, 'Edge CDP')
  const targets = await (await fetch(debuggerURL + '/json/list')).json()
  socket = new WebSocket(targets.find(target => target.type === 'page').webSocketDebuggerUrl)
  await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject })
  socket.onmessage = event => {
    const msg = JSON.parse(event.data)
    if (msg.method === 'Fetch.requestPaused') {
      const { requestId, request } = msg.params
      const url = new URL(request.url)
      if (url.origin === base || ['data:', 'about:'].includes(url.protocol)) {
        void send('Fetch.continueRequest', { requestId })
      } else {
        blockedRequests++
        void send('Fetch.failRequest', { requestId, errorReason: 'BlockedByClient' })
      }
      return
    }
    const pair = pending.get(msg.id)
    if (!pair) return
    pending.delete(msg.id)
    if (msg.error) pair.reject(Error(msg.error.message))
    else pair.resolve(msg.result)
  }
  await send('Page.enable')
  await send('Fetch.enable', { patterns: [{ urlPattern: '*', requestStage: 'Request' }] })
  await send('Network.clearBrowserCookies')
  await send('Storage.clearDataForOrigin', { origin: base, storageTypes: 'all' })
  await send('Page.navigate', { url: base + '/trips' })
  await until(() => evaluate('location.pathname==="/login"'), 'anonymous traveler denied saved trips')
  await send('Page.navigate', { url: base + '/register' })
  await until(() => evaluate('!!document.querySelector("#account-email")'), 'registration')
  const email = randomUUID() + '@example.com'
  const password = randomUUID() + 'A9!'
  await input('account-email', email)
  await input('account-password', password)
  await until(() => evaluate(label('Register') + '?.disabled===false'), 'enabled register')
  await click('Register')
  await visible('Account created. Sign in to continue.')
  await input('account-email', email)
  await input('account-password', password)
  await click('Sign in')
  await until(() => evaluate('location.pathname==="/dashboard"'), 'signed-in dashboard')
  await send('Page.navigate', { url: base + '/planner' })
  await visible('Generate AI itinerary')
  await resize(1440, 900)
  await click('Generate AI itinerary')
  await visible('Enter a destination.')
  assert.equal(await evaluate('document.activeElement.id'), 'trip-destination')
  assert.equal(generateCount, 0)
  await input('trip-destination', 'Kyoto')
  await input('trip-start_date', '2030-04-10')
  await input('trip-end_date', '2030-04-11')
  await input('trip-budget', '100.00')
  await input('trip-currency', 'USD')
  await input('trip-interests', 'Museums')
  await click('Preview itinerary')
  await visible('Synthetic itinerary preview')
  await click('Back to form')
  await evaluate(label('Preview itinerary') + '.focus()')
  await key('Tab')
  assert.equal(await evaluate('document.activeElement.textContent.trim()'), 'Generate AI itinerary')
  const initialUsage = await (await fetch(api + '/__itinerary_browser_fixture')).json()
  const firstGeneration = generationGate = responseGate()
  await key('Enter')
  await evaluate(label('Generate AI itinerary') + '.click()')
  await visible('Generating itinerary')
  firstGeneration.release()
  await visible('Review AI itinerary draft')
  assert.equal(generateCount, 1)
  const usage = await (await fetch(api + '/__itinerary_browser_fixture')).json()
  assert.equal(usage.reservations, initialUsage.reservations + 1)
  assert.equal(await evaluate('document.activeElement.id'), 'trip-preview-title')
  await visible('Offline AI demonstration')
  await evaluate('document.querySelector(".attraction-details").scrollIntoView()')
  await visible('Offline museum photographer')
  await visible('Entrance price not verified')
  await visible('Over budget')
  await visible('Independently verify')
  assert.equal(await evaluate('document.querySelectorAll(".itinerary-days li.trip-card").length'), 2)
  for (const width of [390, 320]) {
    await resize(width, width === 390 ? 844 : 640)
    assert.equal(await evaluate('getComputedStyle(document.querySelector(".itinerary-periods")).gridTemplateColumns.split(" ").length'), 1)
    assert.equal(await evaluate(label('Save trip') + '?.disabled===false'), true)
  }
  failNextGeneration = 502
  const requestsBeforeFailure = generateCount
  await evaluate(`(() => { const button = ${label('Regenerate AI itinerary')}; button.click(); button.click() })()`)
  await visible('The service could not provide a usable itinerary')
  assert.equal(generateCount, requestsBeforeFailure + 1)
  failNextGeneration = 504
  await click('Regenerate AI itinerary')
  await visible('generation timed out')
  assert.equal(await evaluate('document.querySelectorAll(".itinerary-days li.trip-card").length'), 2)
  await click('Back to form')
  assert.equal(await evaluate('document.getElementById("trip-interests").value'), 'Museums')
  await click('Return to AI draft')
  await visible('Review AI itinerary draft')
  assert.equal(createCount, 0)
  await click('Save trip')
  await visible('Trip saved.')
  assert.equal(createCount, 1)
  const tripURL = await evaluate('location.href')
  await send('Page.reload')
  await visible('Offline AI demonstration')
  await click('Edit trip')
  await click('Regenerate from saved trip')
  await visible('Review AI itinerary draft')
  await click('Cancel edits')
  await visible('Trip budget')
  assert.equal(await evaluate('location.href'), tripURL)
  await click('Edit trip')
  failNextGeneration = 504
  await click('Regenerate from saved trip')
  await visible('generation timed out')
  await click('Cancel edits')
  await visible('Trip budget')
  await click('Edit trip')
  await click('Regenerate from saved trip')
  await visible('Review AI itinerary draft')
  await evaluate('document.querySelector(".itinerary-days details").open=true; document.querySelector(".itinerary-days input").id="test-activity-title"')
  await input('test-activity-title', 'Reviewed browser activity')
  await click('Save changes')
  await visible('Changes saved.')
  await send('Page.reload')
  await visible('Reviewed browser activity')
  await click('Edit trip')
  await click('Regenerate from saved trip')
  await visible('Review AI itinerary draft')
  conflictNextSave = true
  await click('Save changes')
  await visible('Reload saved trip')
  assert.equal(interceptedConflict, true)
  assert.equal(await evaluate(label('Save changes') + '.disabled'), true)
  await click('Reload saved trip')
  await visible('Concurrent saved activity')
  await click('Edit trip')
  await input('trip-start_date', '2030-04-15')
  await input('trip-end_date', '2030-04-16')
  await click('Review changes')
  await visible('Synthetic activities are examples')
  assert.equal(await has('Offline AI demonstration'), false)
  await send('Page.navigate', { url: base + '/planner' })
  await visible('Generate AI itinerary')
  await input('trip-destination', 'London')
  await input('trip-start_date', '2030-04-10')
  await input('trip-end_date', '2030-05-10')
  await input('trip-budget', '100.00')
  await input('trip-currency', 'USD')
  const requestsBeforeValidation = generateCount
  await click('Generate AI itinerary')
  await visible('AI itineraries support 1 to 30 inclusive days')
  assert.equal(generateCount, requestsBeforeValidation)
  await input('trip-end_date', '2030-05-09')
  await resize(1440, 900)
  await click('Generate AI itinerary')
  await visible('Review AI itinerary draft')
  await visible('Trafalgar Square')
  assert.equal(await evaluate('document.querySelectorAll(".itinerary-days li.trip-card").length'), 30)
  for (const [width, height] of [[390, 844], [320, 640]]) await resize(width, height)
  const requestsBeforeMobile = generateCount
  const mobileGeneration = generationGate = responseGate()
  await click('Regenerate AI itinerary')
  await visible('Generating itinerary')
  mobileGeneration.release()
  await until(() => evaluate(label('Regenerate AI itinerary') + '?.disabled===false'), '30-day mobile regeneration')
  assert.equal(generateCount, requestsBeforeMobile + 1)
  assert.equal(await has('Trafalgar Square'), true)
  assert.equal(await evaluate('document.querySelectorAll(".itinerary-days li.trip-card").length'), 30)
  await click('Back to form')
  await input('trip-destination', 'Rome')
  await click('Generate AI itinerary')
  await visible('The offline demo supports London, Paris, Kyoto, Dubai, and Abu Dhabi')
  await click('Return to AI draft')
  await visible('Trafalgar Square')
  assert.equal(createCount, 1)
  await click('Save trip')
  await visible('Trip saved.')
  assert.equal(createCount, 2)
  await visible('Edit trip')
  await click('Edit trip')
  await click('Regenerate from saved trip')
  await visible('Review AI itinerary draft')
  assert.equal(await evaluate('document.querySelectorAll(".itinerary-days li.trip-card").length'), 30)
  await click('Cancel edits')
  await visible('Trip budget')
  console.log('30-day generation, saved-trip regeneration, 31-day validation, and unsupported-destination recovery passed.')
  console.log('Edge passed at 1440x900, 390x844, 320x640. Keyboard, duplicate submission, validation, retained draft, explicit save, reload, regeneration cancel/failure/edit, and stale revision recovery passed.')
  await send('Page.navigate', { url: base + '/assistant' })
  await visible('Start a conversation')
  await resize(1440, 900)
  await input('assistant-title', 'Lower-cost Kyoto')
  await send('Page.bringToFront')
  await until(() => evaluate('(() => { const title = document.getElementById("assistant-title"); title.focus(); return document.hasFocus() && document.activeElement === title })()'), 'assistant title keyboard focus')
  await key('Tab')
  await until(() => evaluate('document.activeElement.id==="assistant-trip"'), 'assistant trip keyboard focus')
  await click('Load saved trips')
  await until(() => evaluate('[...document.getElementById("assistant-trip").options].some(o=>o.textContent.includes("Kyoto"))'), 'owned trip choices')
  const attachedTrip = await evaluate('[...document.getElementById("assistant-trip").options].find(o=>o.textContent.includes("Kyoto")).value')
  await input('assistant-trip', attachedTrip)
  await click('Create conversation')
  await visible('Open attached trip')
  await input('assistant-question', 'Suggest a cheaper activity for 2030-04-10')
  failNextAssistant = true
  await evaluate(`(() => { const button = ${label('Send')}; button.click(); button.click() })()`)
  await visible('The assistant timed out')
  assert.equal(assistantCount, 1)
  assert.equal(await evaluate('document.getElementById("assistant-question").value'), 'Suggest a cheaper activity for 2030-04-10')
  assert.equal(await evaluate('document.querySelectorAll(".assistant-messages li").length'), 0)
  await click('Send')
  await visible('Review proposed changes for 2030-04-10')
  assert.equal(assistantCount, 2)
  assert.equal(await evaluate('document.querySelectorAll(".assistant-messages li").length'), 2)
  await click('Review proposed changes for 2030-04-10')
  await visible('Review assistant proposal')
  await click('Cancel edits')
  await visible('Review proposed changes for 2030-04-10')
  await resize(390, 844)
  await resize(320, 640)
  await click('Review proposed changes for 2030-04-10')
  await visible('Proposed budget estimates')
  await click('Save changes')
  await visible('Trip changes saved.')
  await send('Page.reload')
  await visible('Lower-cost Kyoto')
  await click('Lower-cost Kyoto')
  await visible('Review proposed changes for 2030-04-10')
  await click('Review proposed changes for 2030-04-10')
  await visible('The conversation or trip changed')
  await click('Delete conversation')
  assert.equal(await evaluate('document.activeElement.textContent.trim()'), 'Keep conversation')
  await click('Keep conversation')
  await visible('Open attached trip')
  await click('Delete conversation')
  await click('Confirm deletion')
  await visible('Conversation deleted.')
  assert.equal(await evaluate(label('Lower-cost Kyoto') + ' === undefined'), true)
  console.log('Assistant passed at 1440x900, 390x844, and 320x640. Keyboard focus, private history reload, trip attachment, duplicate click, timeout draft preservation, proposal cancel and save, stale proposal, and confirmed deletion passed.')
  async function attractionTrip(destination, title, currency) {
    assert.ok(fixtureAuthorization)
    const response = await fetch(api + '/api/v1/trips', {
      method: 'POST',
      headers: { Authorization: fixtureAuthorization, 'Content-Type': 'application/json' },
      body: JSON.stringify({
        destination, currency, travelers: 2, budget: '100.00',
        start_date: '2030-04-10', end_date: '2030-04-10',
        itinerary: { version: 1, days: [{ date: '2030-04-10',
          morning: [{ title, category: 'attraction' }], afternoon: [], evening: [],
        }] },
      }),
    })
    assert.equal(response.status, 201)
    const trip = await response.json()
    await send('Page.navigate', { url: base + '/trips/' + trip.id })
  }
  await attractionTrip('Washington, D.C.', 'Smithsonian National Museum of Natural History', 'USD')
  await visible('$0.00 USD per person')
  await visible('Group entrance cost (2)')
  await visible('Photograph unavailable')
  assert.equal(await evaluate('document.querySelector(".attraction-details a").hostname'), 'naturalhistory.si.edu')
  await resize(1440, 900)
  await resize(390, 844)
  await resize(320, 640)
  await attractionTrip('Athens, Greece', 'Acropolis Museum', 'EUR')
  await visible('USD price unavailable')
  await visible('source currency EUR')
  assert.equal(await evaluate('document.querySelector(".attraction-details a").hostname'), 'www.theacropolismuseum.gr')
  console.log('Admission cards passed at desktop and mobile widths. Free and group totals used USD, missing FX was explicit, and official source links were visible.')

  await send('Page.navigate', { url: base + '/planner' })
  await visible('Preview itinerary')
  mockManualPhotos = true
  await resize(1440, 900)
  await input('trip-destination', 'Athens, Greece')
  await input('trip-start_date', '2030-04-10')
  await input('trip-end_date', '2030-05-09')
  await input('trip-travelers', '2')
  await input('trip-budget', '500.00')
  await input('trip-currency', 'EUR')
  const manualWrites = createCount
  const manualGenerations = generateCount
  await click('Preview itinerary')
  await visible('Synthetic itinerary preview')
  assert.equal(await evaluate('document.querySelectorAll(".itinerary-days > li").length'), 30)
  const period = 'document.querySelector(".itinerary-days > li .itinerary-periods").children[0]'
  const add = period + '.querySelector(".activity-add")'
  const editor = period + '.querySelector("details[open]")'
  const editField = (selector, value) => evaluate(`(() => {
    const element = ${editor}.querySelector(${JSON.stringify(selector)})
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(element), 'value').set.call(element,${JSON.stringify(value)})
    element.dispatchEvent(new Event(element.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }))
  })()`)
  await evaluate(period + '.querySelector("details").open=true')
  await evaluate(editor + '.querySelector("button").click()')
  assert.equal(await evaluate(period + '.innerText.includes("No activities scheduled")'), true)
  assert.equal(await evaluate('document.activeElement === ' + add), true)
  await key('Enter')
  await until(() => evaluate('document.activeElement === ' + editor + '.querySelector("input")'), 'added title focus')
  await editField('input', '   ')
  await click('Save trip')
  await visible('Enter a title for each activity')
  assert.equal(await evaluate('document.activeElement === ' + editor + '.querySelector("input")'), true)
  assert.equal(createCount, manualWrites)
  await editField('input', 'Acropolis Museum')
  await editField('textarea', 'Explore the exhibits.')
  const stalePhoto = photoGate = responseGate()
  const staleAdmission = admissionGate = responseGate()
  await editField('select', 'attraction')
  await evaluate('document.activeElement.blur()')
  await visible('Loading photograph')
  await visible('Checking entrance price')
  await until(() => stalePhoto.entered && staleAdmission.entered, 'old enrichment requests in flight')
  await editField('input', 'Replacement museum')
  stalePhoto.release()
  staleAdmission.release()
  await until(() => stalePhoto.finished && staleAdmission.finished, 'obsolete enrichment finished or cancelled')
  assert.equal(await has('Offline museum photographer'), false)
  assert.equal(await has('General adult admission'), false)
  assert.equal(await has('Replacement museum'), true)
  const delayedAdmission = admissionGate = responseGate()
  await editField('input', 'Acropolis Museum')
  await evaluate('document.activeElement.blur()')
  await visible('Offline museum photographer')
  assert.equal(await has('General adult admission'), false)
  delayedAdmission.release()
  await visible('General adult admission')
  await visible('EUR 40.00')
  const delayedPhoto = photoGate = responseGate()
  await editField('input', 'Acropolis Museum!')
  await visible('General adult admission')
  assert.equal(await has('Offline museum photographer'), false)
  delayedPhoto.release()
  await visible('Offline museum photographer')
  await editField('input', 'Acropolis Museum')
  await visible('General adult admission')
  assert.equal(await evaluate('document.querySelectorAll(".itinerary-days details[open]").length'), 1)
  for (const [width, height, maxWidth, maxHeight] of [
    [1440, 900, 240, 160], [390, 844, 180, 120], [320, 640, 180, 120],
  ]) {
    await resize(width, height)
    const [photoWidth, photoHeight] = await evaluate(`(() => {
      const box = ${period}.querySelector('img').getBoundingClientRect()
      return [box.width, box.height]
    })()`)
    assert.ok(photoWidth > 0 && photoHeight > 0 && photoWidth <= maxWidth && photoHeight <= maxHeight)
  }
  await editField('select', 'activity')
  assert.equal(await has('Offline museum photographer'), false)
  await until(() => evaluate('!document.querySelector(".budget-metrics") || !document.querySelector(".budget-metrics").innerText.includes("EUR 40.00")'), 'old admission hidden')
  await editField('select', 'attraction')
  await visible('General adult admission')
  for (let index = 1; index < 8; index++) {
    await evaluate(add + '.click()')
    await editField('input', 'Extra activity ' + index)
  }
  assert.equal(await evaluate(add + '.disabled'), true)
  await visible('Maximum of eight activities per period.')
  await evaluate(editor + '.querySelector("button").click()')
  assert.equal(await evaluate(add + '.disabled'), false)
  assert.equal(createCount, manualWrites)
  assert.equal(generateCount, manualGenerations)
  await click('Save trip')
  await visible('Trip saved.')
  await send('Page.reload')
  await visible('Explore the exhibits.')
  await visible('Extra activity 6')
  assert.equal(await has('Extra activity 7'), false)
  await click('Edit trip')
  await click('Review changes')
  await evaluate(period + '.querySelector("details").open=true')
  await editField('input', 'Cancelled replacement')
  await click('Cancel edits')
  await visible('Explore the exhibits.')
  assert.equal(await has('Cancelled replacement'), false)
  await click('Edit trip')
  await click('Review changes')
  await evaluate(period + '.querySelector("details").open=true')
  await editField('input', 'Stale replacement')
  conflictNextSave = true
  await click('Save changes')
  await visible('Reload saved trip')
  assert.equal(interceptedConflict, true)
  await click('Reload saved trip')
  await visible('Concurrent saved activity')
  console.log('Manual 30-day activity editing passed at 1440x900, 390x844, and 320x640. Verified keyboard focus, add/edit/category/remove, empty periods, the 8-entry limit, stale enrichment, save/reload, cancel and revision conflict with no AI generation.')
  const pdfFolder = resolve('node_modules', '.task15-download-' + randomUUID())
  await mkdir(pdfFolder)
  await send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: pdfFolder })
  const generationBeforePdf = generateCount
  await resize(1440, 900)
  failNextPdf = true
  await click('Download PDF')
  await visible('The itinerary PDF could not be downloaded. Try again.')
  await resize(390, 844)
  await evaluate(label('Download PDF') + '.focus()')
  await key('Enter')
  await until(async () => (await readdir(pdfFolder)).some(name => name.endsWith('.pdf')), 'mobile itinerary PDF file')
  const downloads = await readdir(pdfFolder)
  assert.equal(downloads.length, 1)
  assert.match(downloads[0], /^Athens-Greece-\d{4}-\d{2}-\d{2}\.pdf$/)
  const pdfPath = resolve(pdfFolder, downloads[0])
  assert.equal((await readFile(pdfPath)).subarray(0, 5).toString(), '%PDF-')
  assert.equal(pdfCount, 2)
  assert.equal(generateCount, generationBeforePdf)
  assert.equal(await has('The itinerary PDF could not be downloaded.'), false)
  await unlink(pdfPath)
  await rmdir(pdfFolder)
  console.log('PDF download passed on desktop and mobile. Verified failure feedback, keyboard retry, filename, binary download, and no generation request.')

  const savedWithoutPhoto = await fetch(api + '/api/v1/trips', {
    method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: fixtureAuthorization },
    body: JSON.stringify({
      destination: 'Barcelona, Spain', start_date: '2030-04-10', end_date: '2030-04-10',
      travelers: 1, budget: '100.00', currency: 'EUR',
      itinerary: { version: 1, days: [{
        date: '2030-04-10', morning: [{ title: 'Gothic Quarter', category: 'attraction' }],
        afternoon: [], evening: [],
      }] },
    }),
  })
  assert.equal(savedWithoutPhoto.status, 201)
  const photoTrip = await savedWithoutPhoto.json()
  const photoBefore = generateCount
  const writesBefore = createCount
  await send('Page.navigate', { url: base + '/trips/' + photoTrip.id })
  await visible('Gothic Quarter')
  await evaluate('document.querySelector(".attraction-details").scrollIntoView()')
  await visible('C messier')
  await until(() => evaluate('document.querySelector(".attraction-media img, img.attraction-media")?.naturalWidth > 0'),
    'progressive saved attraction image')
  assert.equal(gothicPhotoRequests, 2)
  assert.equal(generateCount, photoBefore)
  assert.equal(createCount, writesBefore)
  const unchanged = await fetch(api + '/api/v1/trips/' + photoTrip.id, {
    headers: { Authorization: fixtureAuthorization },
  })
  assert.deepEqual(await unchanged.json(), photoTrip)
  brokenPhotoTripId = photoTrip.id
  await send('Page.reload')
  await visible('Gothic Quarter')
  await evaluate('document.querySelector(".attraction-details").scrollIntoView()')
  await visible('C messier')
  assert.equal(storedPhotoRecoveries, 1)
  assert.equal(gothicPhotoRequests, 3)
  assert.equal(generateCount, photoBefore)
  console.log('Signed-in saved Gothic Quarter fixture recovered once from busy and from a broken stored URL without regeneration.')
  if (process.env.TRAVEL_BROWSER_OPERATOR_PASSWORD) {
    await resize(1440, 900)
    await send('Page.navigate', { url: base + '/admin/users' })
    await until(() => evaluate('location.pathname==="/dashboard"'), 'traveler denied admin page')
    const overviewBeforeTraveler = overviewRequests
    const recentBeforeTraveler = recentRequests
    await send('Page.navigate', { url: base + '/admin' })
    await until(() => evaluate('location.pathname==="/dashboard"'), 'traveler denied admin dashboard')
    assert.equal(overviewRequests, overviewBeforeTraveler)
    assert.equal(recentRequests, recentBeforeTraveler)
    await send('Page.navigate', { url: base + '/admin/analytics' })
    await until(() => evaluate('location.pathname==="/dashboard"'), 'traveler denied analytics')
    await send('Page.navigate', { url: base + '/admin/activity' })
    await until(() => evaluate('location.pathname==="/dashboard"'), 'traveler denied activity')
    await click('Sign out')
    await until(() => evaluate('!!document.getElementById("account-email")'), 'operator login')
    await input('account-email', 'operator@example.com')
    await input('account-password', process.env.TRAVEL_BROWSER_OPERATOR_PASSWORD)
    await click('Sign in')
    await until(() => evaluate('location.pathname==="/dashboard"'), 'operator dashboard')

    const choose = text => evaluate('[...document.querySelectorAll("a")].find(a=>a.textContent.trim()===' + JSON.stringify(text) + ').click()')
    await choose('Users')
    await visible('Your account')
    await input('admin-user-search', email)
    await input('admin-user-role', 'user')
    await input('admin-user-status', 'true')
    await click('Search users')
    await until(() => evaluate('document.querySelectorAll(".admin-record").length === 1'), 'filtered account')
    await visible(email)
    await evaluate('window.confirm = () => false')
    await click('Deactivate')
    assert.equal(await has('Account deactivated.'), false)
    await evaluate('window.confirm = () => true')
    await click('Deactivate')
    await visible('Existing sessions were revoked.')
    await visible('No accounts match these filters.')
    await input('admin-user-status', 'false')
    await click('Search users')
    await visible(email)
    await click('Activate')
    await visible('Account activated.')

    await choose('Destinations and recommendations')
    await visible('No destinations on this page.')
    await click('Add destination')
    assert.equal(await evaluate('document.activeElement.id'), 'catalog-name')
    await input('catalog-name', 'Fixture Harbor')
    await input('catalog-recommendation', 'Visit the waterfront.')
    await click('Save destination')
    await visible('Destination added.')
    await visible('Visit the waterfront.')

    async function checkPlanner(name, recommendation) {
      await choose('Trip planner')
      await visible('Destination recommendations')
      await evaluate('document.querySelector(".destination-recommendations summary").click()')
      await visible(recommendation)
      await click('Use ' + name)
      await until(() => evaluate('document.getElementById("trip-destination").value===' + JSON.stringify(name)), 'planner destination prefill')
    }
    await checkPlanner('Fixture Harbor', 'Visit the waterfront.')
    await choose('Destinations and recommendations')
    await visible('Fixture Harbor')
    for (const [width, height] of [[390, 844], [320, 640]]) {
      await resize(width, height)
      await evaluate(label('Edit') + '.focus()')
      await key('Enter')
      await until(() => evaluate('document.activeElement.id==="catalog-name"'), 'catalog editor keyboard focus')
      await key('Tab')
      assert.equal(await evaluate('document.activeElement.id'), 'catalog-recommendation')
      await click('Cancel editing')
    }
    await click('Edit')
    await input('catalog-name', 'Fixture Port')
    await input('catalog-recommendation', 'Explore the market.')
    await click('Save destination')
    await visible('Destination updated.')
    await visible('Explore the market.')
    await resize(1440, 900)
    await checkPlanner('Fixture Port', 'Explore the market.')
    await choose('Destinations and recommendations')
    await visible('Fixture Port')
    await resize(390, 844)
    await evaluate('window.confirm = () => false')
    await click('Delete')
    assert.equal(await has('Destination deleted.'), false)
    await evaluate('window.confirm = () => true')
    await click('Delete')
    await visible('Destination deleted.')
    await visible('No destinations on this page.')
    await send('Page.navigate', { url: base + '/planner' })
    await visible('Generate AI itinerary')
    await until(() => evaluate('!document.querySelector(".destination-recommendations")'), 'removed planner recommendation')
    console.log('Task 13 passed at 1440x900, 390x844, and 320x640. Admin route denial, user filters and status changes, catalog CRUD, keyboard focus, and planner recommendations passed.')

    await resize(1440, 900)
    await choose('Analytics')
    await visible('Successful AI itinerary operations')
    await visible('Monthly traveler sign-ups')
    await visible('No destinations meet the reporting threshold')
    await visible('Unavailable')
    await input('analytics-period', '1')
    await until(() => evaluate('document.querySelector(".report-chart")?.children.length === 1'), 'filtered monthly analytics')
    await evaluate('[...document.querySelectorAll("summary")].find(x=>x.textContent.includes("Monthly estimates")).click()')
    await visible('No live-provider requests')

    await choose('System and audit activity')
    await visible('destination deleted')
    await visible('HTTP 503')
    await input('activity-kind', 'audit')
    await input('activity-code', 'destination_deleted')
    await click('Apply filters')
    await until(() => evaluate('document.querySelectorAll(".admin-record").length === 1 && document.querySelector(".admin-record").textContent.includes("destination deleted")'), 'filtered audit activity')
    for (const [width, height] of [[390, 844], [320, 640]]) {
      await resize(width, height)
      await evaluate('document.getElementById("activity-kind").focus()')
      await key('Tab')
      assert.equal(await evaluate('document.activeElement.id'), 'activity-code')
      await choose('Analytics')
      await visible('Estimated AI costs')
      await resize(width, height)
      await choose('System and audit activity')
      await visible('HTTP 503')
    }
    await input('activity-kind', 'system')
    await input('activity-code', 'unhandled_error')
    await click('Apply filters')
    await visible('No activity matches these filters.')
    console.log('Task 14 passed at 1440x900, 390x844, and 320x640. Charts, unknown usage and cost coverage, audit filters, sanitized errors, empty results, keyboard focus, and admin route denial passed.')

    await resize(1440, 900)
    const overviewBeforeAdmin = overviewRequests
    const recentBeforeAdmin = recentRequests
    failNextOverview = true
    await choose('Admin dashboard')
    await visible('Could not load the administrative overview.')
    await visible('destination deleted')
    assert.equal(overviewRequests, overviewBeforeAdmin + 1)
    assert.equal(recentRequests, recentBeforeAdmin + 1)
    assert.equal(await evaluate('document.querySelectorAll("section[aria-labelledby=admin-activity-heading] li").length'), 5)
    assert.equal(await evaluate('document.querySelectorAll("nav[aria-label=\'Quick administration links\'] a").length'), 4)
    await click('Retry overview')
    await visible('Total accounts')
    await visible('Traveler registrations this month')
    await visible('AI quota reservations this month')
    await visible('No destinations meet the reporting threshold this month.')
    await visible('No live-provider requests')
    assert.equal(recentRequests, recentBeforeAdmin + 1)

    failNextRecent = true
    await send('Page.reload')
    await visible('Could not load recent activity.')
    await visible('Total saved trips')
    const overviewBeforeRetry = overviewRequests
    emptyNextRecent = true
    await click('Retry recent activity')
    await visible('No recent administrative or system activity.')
    assert.equal(overviewRequests, overviewBeforeRetry)

    for (const [width, height] of [[390, 844], [320, 640]]) {
      await resize(width, height)
      await evaluate('document.querySelector("nav[aria-label=\'Quick administration links\'] a").focus()')
      await key('Tab')
      assert.equal(await evaluate('document.activeElement.getAttribute("href")'), '/admin/destinations')
      await key('Enter')
      await visible('Add destination')
      await choose('Admin dashboard')
      await visible('Estimated AI costs')
      await visible('destination deleted')
      await resize(width, height)
    }
    console.log('Admin dashboard passed at 1440x900, 390x844, and 320x640. Existing API data, five events, independent retries, empty results, quick links, keyboard navigation, and traveler denial passed.')
  }
  assert.equal(blockedRequests, 0, 'Unexpected external browser requests')
} finally {
  socket?.close()
  edge?.kill()
  server.closeAllConnections()
  server.close()
}
