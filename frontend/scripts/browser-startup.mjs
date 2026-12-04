import { spawn } from 'node:child_process'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { basename, join } from 'node:path'
import { platform } from 'node:process'
import { setTimeout as wait } from 'node:timers/promises'

const startupReasons = [
  ['sandbox_unavailable', /no usable sandbox|running as root without --no-sandbox|failed to move to new namespace|suid sandbox helper binary/i],
  ['shared_library_missing', /error while loading shared libraries/i],
  ['profile_unavailable', /user data directory is already in use|singletonlock|failed to create a processsingleton/i],
  ['display_unavailable', /missing x server|failed to open display/i],
  ['debug_address_unavailable', /bind\(\) failed|cannot start http server for devtools/i],
  ['unrecognized_option', /unrecognized option|unknown flag/i],
]

async function launch(binary, profile, sandbox) {
  const args = [
    '--headless=new', '--no-first-run', '--disable-background-networking', '--disable-component-update',
    '--no-proxy-server',
    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
    '--remote-debugging-address=127.0.0.1', '--remote-debugging-port=0',
    '--user-data-dir=' + profile,
    ...(platform === 'linux' ? ['--disable-dev-shm-usage'] : []),
    ...(!sandbox ? ['--no-sandbox'] : []),
    'about:blank',
  ]
  let child
  try {
    child = spawn(binary, args, { windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'] })
  } catch (error) {
    return { diagnostic: `browser=${basename(binary)} platform=${platform} spawn_error=${error.code ?? 'UNKNOWN'} cdp=profile_port_not_ready stderr_bytes=0` }
  }
  let exited
  let spawnError
  let stderr = ''
  let stderrBytes = 0
  let port
  let observedCDP = 'profile_port_not_ready'
  child.on('error', error => { spawnError = error.code ?? 'UNKNOWN' })
  child.stderr.setEncoding('utf8')
  child.stderr.on('data', chunk => {
    stderrBytes += Buffer.byteLength(chunk)
    stderr = (stderr + chunk).slice(-8192)
  })
  const closed = new Promise(resolve => child.once('close', (code, signal) => {
    exited = { code, signal }
    resolve()
  }))
  const stop = async () => {
    if (!exited && !spawnError) child.kill()
    await Promise.race([closed, wait(1000, undefined, { ref: false })])
  }

  const deadline = performance.now() + 10000
  while (performance.now() < deadline && !exited && !spawnError) {
    try {
      const activePort = await readFile(join(profile, 'DevToolsActivePort'), 'utf8')
      if (!port) {
        const candidate = Number(activePort.split(/\r?\n/, 1)[0])
        if (Number.isInteger(candidate) && candidate > 0 && candidate <= 65535) port = candidate
      }
      if (port) {
        observedCDP = 'endpoint_not_ready'
        const response = await fetch(`http://127.0.0.1:${port}/json/list`, {
          signal: AbortSignal.timeout(300),
          redirect: 'error',
        })
        if (response.ok) {
          observedCDP = 'page_target_not_ready'
          const targets = await response.json()
          const target = targets.find(item => item.type === 'page' && item.url === 'about:blank')
          if (target?.webSocketDebuggerUrl) {
            const url = new URL(target.webSocketDebuggerUrl)
            if (url.origin === `ws://127.0.0.1:${port}` && url.pathname.startsWith('/devtools/page/')) {
              return { url: url.href, stop }
            }
          }
        }
      }
    } catch {
      // During startup the port file, endpoint and page target can appear at different times.
    }
    await wait(100)
  }
  const reason = startupReasons.find(([, pattern]) => pattern.test(stderr))?.[0] ?? 'unclassified_startup_failure'
  const status = spawnError ? `spawn_error=${spawnError}`
    : exited ? `exit_code=${exited.code} signal=${exited.signal ?? 'none'}` : 'startup_timeout'
  const diagnostic = `browser=${basename(binary)} platform=${platform} sandbox=${sandbox} ${status} cdp=${observedCDP} reason=${reason} stderr_bytes=${stderrBytes}`
  await stop()
  return { sandboxRejected: Boolean(exited && reason === 'sandbox_unavailable'), diagnostic }
}

async function isolatedLaunch(binary, sandbox) {
  const profile = await mkdtemp(join(tmpdir(), 'travel-browser-'))
  const clean = () => rm(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 })
  let browser
  try {
    browser = await launch(binary, profile, sandbox)
  } catch (error) {
    await clean()
    throw error
  }
  if (!browser.url) {
    await clean()
    return browser
  }
  return {
    url: browser.url,
    async close() {
      await browser.stop()
      await clean()
    },
  }
}

export async function startBrowser() {
  const binary = process.env.EDGE_BINARY ?? (platform === 'win32'
    ? 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
    : 'google-chrome')
  let browser = await isolatedLaunch(binary, true)
  if (browser.sandboxRejected && platform === 'linux' && process.env.CI === 'true'
      && process.env.TRAVEL_CI_BROWSER_SANDBOX_FALLBACK === '1') {
    console.warn(`Sandboxed browser startup failed: ${browser.diagnostic}. Retrying the isolated offline CI browser once.`)
    browser = await isolatedLaunch(binary, false)
  }
  if (!browser.url) throw new Error(`Browser CDP startup failed: ${browser.diagnostic}`)
  return browser
}
