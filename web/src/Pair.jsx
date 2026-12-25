import { useState } from 'react'
import { call } from './api.js'

/** The only thing a device sees before it is paired. */
export default function Pair({ onDone }) {
  const [code, setCode] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function send(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await call('/api/pair', { code })
      onDone()
    } catch (problem) {
      setError(problem.message)
    }
    setBusy(false)
  }
  return (
    <main className="max-w-md mx-auto px-4 py-10">
      <h1 className="text-xl font-semibold">TrafficLens</h1>
      <form className="card mt-4" onSubmit={send}>
        <h2 className="font-semibold">Pair this device</h2>
        <p className="mt-1">
          On the laptop, open TrafficLens, go to “Watch from another device” and press “Make a code”. Type that code here.
        </p>
        <label className="block mt-4">
          <span className="block text-soft text-sm mb-1">Code</span>
          <input className="field w-full text-lg tracking-widest uppercase" value={code} required maxLength={12}
            autoComplete="one-time-code" autoCapitalize="characters" autoCorrect="off" spellCheck={false}
            onChange={(event) => setCode(event.target.value)} />
        </label>
        <button className="button primary mt-4 w-full" disabled={busy}>Pair</button>
        {error && <p role="alert" className="mt-3 font-medium">▲ {error}</p>}
      </form>
    </main>
  )
}
