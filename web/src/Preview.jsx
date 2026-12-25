import { useEffect, useRef, useState } from 'react'
import { call, request } from './api.js'

/** A live picture for 60 seconds, only after pressing the button. The server ends it in any case. */
export default function Preview({ available }) {
  const [run, setRun] = useState(null) // {ticket, after}
  const [picture, setPicture] = useState(null)
  const [left, setLeft] = useState(null)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const shown = useRef(null)

  function show(blob) {
    const old = shown.current
    shown.current = blob && URL.createObjectURL(blob)
    setPicture(shown.current)
    if (old) URL.revokeObjectURL(old)
  }

  async function open() {
    setBusy(true)
    setMessage('')
    try {
      const started = await call('/api/preview', {})
      setLeft(started.seconds)
      setRun(started)
    } catch (problem) {
      setMessage(problem.message)
    }
    setBusy(false)
  }

  useEffect(() => {
    if (!run) return
    let closed = false
    async function watch() {
      let after = run.after
      while (!closed) {
        try {
          const answer = await request(`/api/preview/${run.ticket}?after=${after}`)
          if (closed) return
          setLeft(Number(answer.headers.get('X-Left')))
          if (answer.status === 200) {
            after = Number(answer.headers.get('X-Frame'))
            show(await answer.blob())
            setMessage('')
          } else {
            show(null)
            setMessage('Waiting for a picture from the camera.')
          }
        } catch (problem) {
          if (closed) return
          setMessage(problem.status === 410 ? 'The live picture has stopped. Press the button to see it again.' : problem.message)
          setRun(null)
          return
        }
      }
    }
    watch()
    const hidden = () => document.visibilityState === 'hidden' && setRun(null)
    document.addEventListener('visibilitychange', hidden)
    window.addEventListener('pagehide', hidden)
    return () => {
      closed = true
      show(null)
      document.removeEventListener('visibilitychange', hidden)
      window.removeEventListener('pagehide', hidden)
      fetch(`/api/preview/${run.ticket}/stop`, { method: 'POST', headers: { 'X-TrafficLens': '1' }, keepalive: true }).catch(() => {})
    }
  }, [run])

  return (
    <section className="card">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-semibold">Live picture</h2>
          <p className="text-soft text-sm">
            {run ? `Stops in ${left} s.` : 'Small and live for 60 seconds. It is not recorded, and the laptop shows that you are watching.'}
          </p>
        </div>
        {run
          ? <button className="button" onClick={() => setRun(null)}>Close picture</button>
          : <button className="button" disabled={busy || !available} onClick={open}>Show live picture</button>}
      </div>
      {!available && !run && <p className="text-soft text-sm mt-2">Available while the camera is being counted.</p>}
      {picture && <img className="mt-3 w-full max-w-[640px] rounded-md" src={picture} alt="Live picture of the road with the counting lines" />}
      {message && <p role="status" className="mt-3">{message}</p>}
    </section>
  )
}
