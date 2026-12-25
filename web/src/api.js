import { useCallback, useEffect, useRef, useState } from 'react'

const TIMEOUT = 8000
export const isLaptop = ['127.0.0.1', 'localhost'].includes(window.location.hostname)

const NO_ANSWER = isLaptop
  ? 'TrafficLens is not answering. Is its PowerShell window still open?'
  : 'No connection to the laptop. Check that Tailscale is on, on this device and on the laptop.'

function problem(message, details) {
  return Object.assign(new Error(message), details)
}

/** Fetch from the server. Errors have `offline` if there was no answer, or the `status` number. */
export async function request(path, options = {}) {
  let answer
  try {
    answer = await fetch(path, { signal: AbortSignal.timeout(TIMEOUT), ...options })
  } catch {
    throw problem(NO_ANSWER, { offline: true })
  }
  if ([502, 503, 504].includes(answer.status)) {
    throw problem('The laptop is online, but TrafficLens is not running on it.', { offline: true })
  }
  if (!answer.ok) {
    const { detail } = await answer.json().catch(() => ({}))
    throw problem(typeof detail === 'string' ? detail : 'That did not work. Check what you typed.', { status: answer.status })
  }
  return answer
}

export async function call(path, body) {
  const answer = await request(path, body === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-TrafficLens': '1' },
    body: JSON.stringify(body),
  })
  return answer.json()
}

/** Fetch now, every few seconds, and when the page is shown again. Keeps the last data after an error. */
export function usePolling(path, seconds) {
  const [state, setState] = useState({ data: null, error: null, path: null, at: null })
  const latest = useRef(0)
  const load = useCallback(async () => {
    if (!path) return
    const ticket = ++latest.current
    try {
      const data = await call(path)
      if (ticket === latest.current) setState({ data, error: null, path, at: Date.now() })
    } catch (error) {
      if (ticket === latest.current) setState((old) => ({ ...old, error }))
    }
  }, [path])
  useEffect(() => {
    let timer
    let stopped = false
    // The next request waits for the last one, so a slow connection does not pile them up.
    const next = async () => {
      await load()
      if (!stopped) timer = setTimeout(next, seconds * 1000)
    }
    const shown = () => document.visibilityState === 'visible' && load()
    next()
    document.addEventListener('visibilitychange', shown)
    return () => {
      stopped = true
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', shown)
    }
  }, [load, seconds])
  return { ...state, reload: load, stale: state.path !== path }
}

/** The time now, updated every second. */
export function useNow() {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])
  return now
}

export const number = (value) => (value === null || value === undefined ? 'no video' : value.toLocaleString('en-IN'))

export function duration(seconds) {
  if (seconds < 60) return `${Math.round(seconds)} s`
  const minutes = Math.floor(seconds / 60)
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`
}

export const dayName = (day) =>
  new Date(`${day}T00:00:00Z`).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' })

export const indiaTime = (when, options) => new Date(when).toLocaleString('en-GB', { timeZone: 'Asia/Kolkata', ...options })
