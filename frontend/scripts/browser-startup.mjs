import { basename } from 'node:path'
import { chromium } from 'playwright-core'

const startupReasons = [
  ['sandbox_unavailable', /no usable sandbox|running as root without --no-sandbox|failed to move to new namespace|suid sandbox helper binary/i],
  ['shared_library_missing', /error while loading shared libraries|host system is missing dependencies/i],
  ['executable_unavailable', /executable doesn't exist|failed to launch: error: spawn.*(?:ENOENT|EACCES)/i],
  ['profile_unavailable', /user data directory is already in use|singletonlock|failed to create a processsingleton/i],
  ['display_unavailable', /missing x server|failed to open display/i],
  ['bus_unavailable', /failed to connect to the bus/i],
  ['startup_timeout', /Timeout \d+ms exceeded/i],
]

function startupDiagnostic(error, sandbox) {
  // Do not print Playwright's call log. It may contain full paths or raw system messages.
  const log = String(error?.message ?? '').slice(-24576)
  const reasons = startupReasons.filter(([, pattern]) => pattern.test(log)).map(([reason]) => reason)
  const sourceLocations = [...new Set([...log.matchAll(
    /(?:\[|:)(ERROR|FATAL|WARNING):[\w/.-]*?([\w-]+\.cc):(\d{1,6})\]/g,
  )].map(([, level, file, line]) => `${level}:${file}:${line}`))].slice(0, 8)
  const processExit = log.match(/process did exit: exitCode=(\d+|null), signal=(SIG[A-Z]+|null)/)
  const launched = /<launched> pid=\d+/.test(log)
  const browser = process.env.EDGE_BINARY ? basename(process.env.EDGE_BINARY)
    : process.platform === 'win32' ? 'msedge' : 'managed-chromium'
  return {
    sandboxRejected: reasons.includes('sandbox_unavailable'),
    message: [
      `browser=${browser} platform=${process.platform} sandbox=${sandbox}`,
      `diagnostics=${reasons.join(',') || 'unclassified_launch_failure'}`,
      `chromium_sources=${sourceLocations.join(',') || 'none'}`,
      `process_started=${launched}`,
      processExit ? `exit_code=${processExit[1]} signal=${processExit[2]}` : 'exit_status=unreported',
    ].join(' '),
  }
}

export async function startBrowser() {
  const options = {
    headless: true,
    timeout: 10000,
    args: ['--no-proxy-server', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'],
    ...(process.env.EDGE_BINARY ? { executablePath: process.env.EDGE_BINARY }
      : process.platform === 'win32' ? { channel: 'msedge' } : {}),
  }
  try {
    return await chromium.launch({ ...options, chromiumSandbox: true })
  } catch (error) {
    const diagnostic = startupDiagnostic(error, true)
    if (!diagnostic.sandboxRejected || process.platform !== 'linux'
        || process.env.CI !== 'true' || process.env.TRAVEL_CI_BROWSER_SANDBOX_FALLBACK !== '1') {
      throw new Error(`Browser startup failed: ${diagnostic.message}`)
    }
    console.warn(`Sandboxed browser startup failed: ${diagnostic.message}. Retrying the isolated offline CI browser once.`)
    try {
      return await chromium.launch({ ...options, chromiumSandbox: false })
    } catch (retryError) {
      throw new Error(`Browser startup failed: ${startupDiagnostic(retryError, false).message}`)
    }
  }
}
