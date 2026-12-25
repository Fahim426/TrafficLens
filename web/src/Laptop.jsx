import { duration, usePolling } from './api.js'

const long = (seconds) => (seconds >= 86400 ? `${Math.floor(seconds / 86400)} d ${Math.floor((seconds % 86400) / 3600)} h` : duration(seconds))

/** How the laptop is doing, and what happened while nobody was looking. */
export default function Laptop({ health, alerts }) {
  const events = usePolling('/api/events', 30)
  if (!health) return null
  const figures = [
    ['Laptop on for', long(health.computer_uptime)],
    ['TrafficLens running for', long(health.app_uptime)],
    ['Graphics card', health.gpu_temperature == null ? '–' : `${health.gpu_temperature} °C`],
    ['Free disk space', health.disk_free_gb == null ? '–' : `${Math.floor(health.disk_free_gb)} GB`],
  ]
  return (
    <section className="card">
      <h2 className="font-semibold">Laptop</h2>
      <dl className="grid grid-cols-2 sm:grid-cols-4 gap-3 mt-2">
        {figures.map(([label, value]) => (
          <div key={label} className="min-w-0">
            <dt className="text-soft text-sm">{label}</dt>
            <dd className="text-xl font-semibold tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      {alerts && (
        <p className="text-soft text-sm mt-4">
          {!alerts.on && 'Email alerts are not set up.'}
          {alerts.on && (alerts.last ? `Email alerts are on. Last signal sent at ${alerts.last}.` : 'Email alerts are on. The first signal is sent after a minute of counting.')}
        </p>
      )}
      {events.data?.length > 0 && (
        <details className="mt-4">
          <summary className="text-soft text-sm">Starts and restarts. Latest: {events.data[0].time}</summary>
          <div className="max-h-72 overflow-y-auto mt-2">
            <table>
              <thead><tr><th>When</th><th>What happened</th></tr></thead>
              <tbody>
                {events.data.map((event) => (
                  <tr key={event.id}>
                    <td className="tabular-nums whitespace-nowrap">{event.time}</td>
                    <td>{event.text}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </section>
  )
}
