import { useState } from 'react'
import { call, usePolling } from './api.js'

const STEPS = {
  missing: 'Tailscale is not installed on this laptop. Install it from tailscale.com/download and sign in.',
  signed_out: 'Tailscale is not connected on this laptop. Open Tailscale and sign in.',
  off: 'Tailscale is ready, but it does not share this page yet. Run this once in PowerShell:',
  public: 'This page is open to the public internet through Tailscale Funnel. TrafficLens refuses those visitors, but turn it off in PowerShell:',
}
const COMMANDS = { off: 'tailscale serve --bg 8000', public: 'tailscale funnel reset' }

/** On the laptop only: the private address, and which devices may use it. */
export default function Devices() {
  const remote = usePolling('/api/remote', 15)
  const [name, setName] = useState('')
  const [role, setRole] = useState('viewer')
  const [preview, setPreview] = useState(false)
  const [offer, setOffer] = useState(null)
  const devices = usePolling('/api/devices', offer ? 3 : 15) // quicker while a code waits to be used
  const [error, setError] = useState('')

  async function send(path, body = {}) {
    setError('')
    try {
      const answer = await call(path, body)
      devices.reload()
      return answer
    } catch (problem) {
      setError(problem.message)
    }
  }
  async function add(event) {
    event.preventDefault()
    const made = await send('/api/devices', { name, role, preview })
    if (made) {
      setOffer({ ...made, name, before: list.map((device) => device.id) })
      setName('')
      setRole('viewer') // each new device starts with the least access
      setPreview(false)
    }
  }
  const state = remote.data?.state
  const list = devices.data ?? []
  const used = offer && list.some((device) => !offer.before.includes(device.id))
  return (
    <section className="card">
      <h2 className="font-semibold">Watch from another device</h2>
      {state === 'ready' && (
        <p className="mt-1">Open this private address on the other device: <strong className="break-all select-all">{remote.data.address}</strong></p>
      )}
      {STEPS[state] && <p className="mt-1">{state === 'public' && '▲ '}{STEPS[state]}</p>}
      {COMMANDS[state] && <pre className="mt-2 overflow-x-auto select-all">{COMMANDS[state]}</pre>}

      <form className="mt-4 flex flex-wrap items-end gap-3" onSubmit={add}>
        <label className="grow basis-48 max-w-xs">
          <span className="block text-soft text-sm mb-1">Device name</span>
          <input className="field w-full" value={name} maxLength={40} required placeholder="My iPhone"
            onChange={(event) => setName(event.target.value)} />
        </label>
        <label>
          <span className="block text-soft text-sm mb-1">It may</span>
          <select className="field" value={role} onChange={(event) => setRole(event.target.value)}>
            <option value="viewer">Only look at results</option>
            <option value="operator">Look, start and stop</option>
          </select>
        </label>
        <label className="flex items-center gap-2 h-10">
          <input type="checkbox" className="size-4" checked={preview} onChange={(event) => setPreview(event.target.checked)} />
          See the live picture
        </label>
        <button className="button">Make a code</button>
      </form>
      {offer && !used && (
        <p role="status" className="mt-4">
          Code for {offer.name}: <strong className="text-2xl tracking-widest whitespace-nowrap select-all">{offer.code}</strong>
          <span className="block text-soft text-sm">Works once, for {offer.minutes} minutes. Give it only to the person using that device.</span>
        </p>
      )}
      {error && <p role="alert" className="mt-3 font-medium">▲ {error}</p>}

      {list.length > 0 && (
        <div className="overflow-x-auto mt-4">
          <table>
            <thead><tr><th>Paired device</th><th>Tailscale account</th><th>It may</th><th>Live picture</th><th>Last used</th><th /></tr></thead>
            <tbody>
              {list.map((device) => (
                <tr key={device.id}>
                  <td className="font-medium">{device.name}</td>
                  <td className="break-all">{device.login}</td>
                  <td>{device.role === 'operator' ? 'Look, start and stop' : 'Only look'}</td>
                  <td>
                    <input type="checkbox" className="size-4" checked={device.preview} aria-label={`${device.name} may see the live picture`}
                      onChange={(event) => send(`/api/devices/${device.id}`, { preview: event.target.checked })} />
                  </td>
                  <td className="whitespace-nowrap">{device.last_seen}</td>
                  <td className="num">
                    <button className="underline" onClick={() =>
                      window.confirm(`Remove ${device.name}? It can no longer open TrafficLens.`) && send(`/api/devices/${device.id}/remove`)}>
                      Remove
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
