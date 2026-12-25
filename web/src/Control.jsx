import { useState } from 'react'
import { call } from './api.js'

const LOOKS = {
  counting: ['var(--good)', '●'],
  other: ['var(--good)', '●'],
  starting: ['var(--warning)', '◐'],
  stopping: ['var(--warning)', '◐'],
  no_video: ['var(--critical)', '▲'],
  problem: ['var(--critical)', '▲'],
  idle: ['var(--axis)', '○'],
}

/** Camera state, and starting or stopping a survey. */
export default function Control({ status, selected, onChange, allowed }) {
  const [name, setName] = useState('')
  const [kind, setKind] = useState('survey')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  if (!status) return null

  async function send(path, body = {}) {
    setBusy(true)
    setError('')
    try {
      const made = await call(path, body)
      setName('')
      onChange(made.id)
    } catch (problem) {
      setError(problem.message)
    }
    setBusy(false)
  }

  const [color, icon] = LOOKS[status.state]
  const running = ['counting', 'no_video', 'starting', 'stopping'].includes(status.state) || status.state === 'problem'
  const canContinue = !status.survey && selected && selected.kind !== 'file'

  return (
    <section className="card" aria-label="Counting">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <div className="grow min-w-0" role="status">
          <p className="font-semibold flex gap-2">
            <span aria-hidden="true" style={{ color }}>{icon}</span>
            <span>{status.message}{status.survey && status.state !== 'other' ? ` Survey: ${status.survey.name}` : ''}</span>
          </p>
          {status.camera && (
            <p className="text-soft text-sm mt-1">
              Camera {status.camera}. Receiving {status.incoming_fps} and counting {status.counting_fps} frames per second.
              {status.last_frame && ` Last picture ${status.last_frame.slice(11)}.`}
            </p>
          )}
        </div>
        {allowed && status.survey && status.state === 'problem' && (
          <button className="button primary" disabled={busy} onClick={() => send(`/api/surveys/${status.survey.id}/continue`)}>
            Try again
          </button>
        )}
        {allowed && running && (
          <button
            className="button" disabled={busy || status.state === 'stopping'}
            onClick={() => window.confirm('Stop counting? Everything counted so far is kept.') && send('/api/stop')}
          >
            Stop counting
          </button>
        )}
      </div>

      {status.watching.length > 0 && (
        <p className="mt-3">Live picture open now: {status.watching.join(', ')}.</p>
      )}
      {status.warnings.map((text) => (
        <p key={text} className="mt-3 flex gap-2">
          <span aria-hidden="true" style={{ color: 'var(--warning)' }}>▲</span>
          <span>{text}</span>
        </p>
      ))}

      {allowed && status.state === 'idle' && (
        <form
          className="mt-4 flex flex-wrap items-end gap-3"
          onSubmit={(event) => {
            event.preventDefault()
            send('/api/surveys', { name, kind })
          }}
        >
          <label className="grow basis-56 max-w-sm">
            <span className="block text-soft text-sm mb-1">Name of the new count</span>
            <input className="field w-full" value={name} maxLength={60} required
              onChange={(event) => setName(event.target.value)} placeholder="Main junction, January" />
          </label>
          <label>
            <span className="block text-soft text-sm mb-1">Type</span>
            <select className="field" value={kind} onChange={(event) => setKind(event.target.value)}>
              <option value="survey">Field survey</option>
              <option value="test">Camera test</option>
            </select>
          </label>
          <button className="button primary" disabled={busy}>Start counting</button>
          {canContinue && (
            <button type="button" className="button max-w-full" disabled={busy}
              onClick={() => send(`/api/surveys/${selected.id}/continue`)}>
              <span className="truncate">Continue “{selected.name}”</span>
            </button>
          )}
        </form>
      )}
      {error && <p role="alert" className="mt-3 font-medium">▲ {error}</p>}
    </section>
  )
}
