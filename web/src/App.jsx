import { useEffect, useMemo, useState } from 'react'
import { call, dayName, duration, indiaTime, isLaptop, number, useNow, usePolling } from './api.js'
import Control from './Control.jsx'
import Devices from './Devices.jsx'
import Laptop from './Laptop.jsx'
import Pair from './Pair.jsx'
import Preview from './Preview.jsx'
import SurveyReport from './SurveyReport.jsx'
import TrafficChart from './TrafficChart.jsx'

const GROUPS = [['survey', 'Field surveys'], ['test', 'Camera tests'], ['file', 'Video file tests']]

const OLD_SECONDS = 12

export default function App() {
  const me = usePolling('/api/me', 60)
  if (me.data?.role) return <Dashboard me={me.data} onRefused={me.reload} />
  if (me.data) return <Pair onDone={me.reload} />
  return (
    <main className="max-w-md mx-auto px-4 py-10">
      <h1 className="text-xl font-semibold">TrafficLens</h1>
      <p className="mt-2" role="status">{me.error ? `▲ ${me.error.message}` : 'Connecting.'}</p>
      {me.error && <button className="button mt-4" onClick={me.reload}>Try again</button>}
    </main>
  )
}

function Dashboard({ me, onRefused }) {
  const status = usePolling('/api/status', 2)
  const surveys = usePolling('/api/surveys', 15)
  const [chosen, setChosen] = useState(() => Number(window.location.hash.slice(1)) || null) // kept in the address, so a refresh stays here
  const [day, setDay] = useState('')
  const [show, setShow] = useState('all')
  const [view, setView] = useState('results')

  const list = surveys.data ?? []
  const selected = list.find((s) => s.id === chosen) ?? list.find((s) => s.active) ?? list.find((s) => s.kind === 'survey') ?? list[0]
  const reporting = view === 'report' && selected && selected.kind !== 'file'
  const live = status.data && selected && status.data.survey?.id === selected.id
  const path = selected && `/api/surveys/${selected.id}${day ? `?day=${day}` : ''}`
  const results = usePolling(path, live || status.data?.state === 'other' ? 4 : 30)

  function changed(id) {
    if (id) choose(id)
    surveys.reload()
    status.reload()
    results.reload()
  }
  function choose(id) {
    window.history.replaceState(null, '', `#${id}`)
    setChosen(id)
    setDay('')
    setShow('all')
  }

  const refused = status.error?.status === 401
  useEffect(() => {
    if (refused) onRefused() // this device was removed on the laptop
  }, [refused, onRefused])

  const now = useNow()
  const age = status.at ? (now - status.at) / 1000 : 0
  const offline = status.error?.offline || age > OLD_SECONDS
  return (
    <div className="max-w-6xl mx-auto px-4 sm:px-6 py-5 flex flex-col gap-4">
      <header className="flex flex-wrap items-baseline justify-between gap-x-6">
        <h1 className="text-xl font-semibold">TrafficLens</h1>
        <p className="text-soft tabular-nums">
          {indiaTime(now, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit' })} in India
        </p>
      </header>
      {offline && (
        <div role="alert" className="card">
          <p className="font-medium">▲ {status.error?.message ?? 'No answer from the laptop.'}</p>
          {status.at && (
            <p>
              These figures are old. Last update {indiaTime(status.at, { hour: '2-digit', minute: '2-digit', second: '2-digit' })} India
              time, {duration(age)} ago. Trying again.
            </p>
          )}
        </div>
      )}
      {!offline && <Control status={status.data} selected={selected} onChange={changed} allowed={me.can_operate} />}
      {!offline && me.preview && status.data && (
        <Preview available={['counting', 'no_video'].includes(status.data.state)} />
      )}

      {surveys.data && !list.length && (
        <section className="card">
          <h2 className="font-semibold">No results yet</h2>
          {isLaptop ? (
            <>
              <p className="mt-1">Start a count above, or count a video file in PowerShell. It then appears here:</p>
              <pre className="mt-2 overflow-x-auto text-sm">.\run.bat --video "inputs\road.mp4"</pre>
            </>
          ) : <p className="mt-1">Results appear here after the first count on the laptop.</p>}
        </section>
      )}

      {selected && (
        <>
          <div className="flex flex-wrap items-end gap-3">
            <Choice label="Results" value={selected.id} onChange={(v) => choose(Number(v))} className="grow max-w-md">
              {GROUPS.map(([kind, title]) => {
                const items = list.filter((s) => s.kind === kind)
                return items.length > 0 && (
                  <optgroup key={kind} label={title}>
                    {items.map((s) => <option key={s.id} value={s.id}>{s.name} ({s.created})</option>)}
                  </optgroup>
                )
              })}
            </Choice>
            {!reporting && results.data?.days.length > 0 && (
              <Choice label="Period" value={day} onChange={setDay}>
                <option value="">Whole period</option>
                {results.data.days.map((d) => <option key={d} value={d}>{dayName(d)}</option>)}
              </Choice>
            )}
            {!reporting && results.data?.lines.length > 1 && (
              <Choice label="Charts show" value={show} onChange={setShow}>
                <option value="all">All vehicles</option>
                {results.data.lines.map((line, i) => (
                  <option key={i} value={i}>{line.kind === 'pedestrian' ? `Pedestrians, ${line.name}` : line.name}</option>
                ))}
              </Choice>
            )}
          </div>
          {selected.kind !== 'file' && (
            <div className="flex gap-3" role="group" aria-label="What to show">
              {[['results', 'Results'], ['report', 'Survey report']].map(([key, name]) => (
                <button key={key} className={`button ${view === key ? 'primary' : ''}`} aria-pressed={view === key} onClick={() => setView(key)}>{name}</button>
              ))}
            </div>
          )}
          {reporting && (
            <div className={offline ? 'opacity-50' : ''}>
              <SurveyReport key={selected.id} id={selected.id} status={live ? status.data : null} allowed={me.can_operate && !offline} />
            </div>
          )}
          {!reporting && results.error && !offline && <p role="alert" className="card">▲ {results.error.message}</p>}
          {!reporting && results.data && (
            <div className={`flex flex-col gap-4 ${results.stale || offline ? 'opacity-50' : ''}`}>
              <Results data={results.data} show={show} />
              <Files data={results.data} day={day} backups={me.can_operate} />
            </div>
          )}
        </>
      )}
      {!offline && <Laptop health={status.data?.health} alerts={status.data?.alerts} />}
      {me.role === 'owner' && !offline && <Devices />}
      <footer className="text-soft text-sm">
        {me.role === 'viewer' && `This device (${me.name}) can look at results only. `}
        All times are India time. No pictures are stored, except check clips that someone asks for. Counts are automatic, so compare them with a hand count.
      </footer>
    </div>
  )
}

function Choice({ label, value, onChange, className = '', children }) {
  return (
    <label className={`min-w-0 ${className}`}>
      <span className="block text-soft text-sm mb-1">{label}</span>
      <select className="field w-full" value={value} onChange={(event) => onChange(event.target.value)}>{children}</select>
    </label>
  )
}

function Results({ data, show }) {
  const isFile = data.survey.kind === 'file'
  const line = show === 'all' ? null : data.lines[show]
  const series = useMemo(() => {
    if (!line) return [{ name: 'Vehicles', value: (row) => row.vehicles }]
    return line.directions.slice(0, 2).map((way, i) => ({ name: way.name, value: (row) => row.lines[show][i] }))
  }, [line, show])
  const what = !line ? 'Vehicles' : line.kind === 'pedestrian' ? `Pedestrians, ${line.name.toLowerCase()},` : `${line.name} vehicles`
  const { coverage, busiest } = data
  const roads = data.lines.filter((l) => l.kind === 'vehicle')
  const walks = data.lines.length > roads.length
  const none = !coverage.covered

  return (
    <>
      {isFile && <p className="text-soft text-sm">This is a video file test, not a field survey. Times are positions in the video.</p>}
      <div className="grid gap-4 lg:grid-cols-[2fr_3fr]">
        <section className="card flex flex-col justify-between gap-5">
          <div>
            <h2 className="text-soft">Total vehicles</h2>
            <p className="text-5xl font-semibold mt-1">{none ? '–' : number(data.vehicles)}</p>
            <p className="text-soft text-sm mt-1">
              {none ? 'No video yet, so traffic is unknown.' : roads.length > 1 ? 'Each vehicle once, even if it used both roads' : 'Both directions together'}
            </p>
          </div>
          <dl className="grid grid-cols-3 gap-3">
            <Figure label="Pedestrians" value={none || !walks ? '–' : number(data.pedestrians)} note={!walks && 'No footpath line drawn'} />
            <Figure label={isFile ? 'Busiest minute' : 'Busiest hour'} value={busiest ? busiest.label : '–'}
              note={busiest && `${number(busiest.vehicles)} vehicles${busiest.day ? `, ${dayName(busiest.day)}` : ''}`} />
            <Figure label="Video covered" value={coverage.percent === null ? '–' : `${coverage.percent}%`}
              note={`${duration(coverage.covered)} of ${duration(coverage.expected)}`} />
          </dl>
        </section>
        <section className="card">
          <h2 className="font-semibold">By direction</h2>
          <div className="grid gap-x-8 gap-y-4 sm:grid-cols-2 mt-2">
            {data.lines.map((l, i) => (
              <table key={i}>
                <thead><tr><th>{l.kind === 'pedestrian' ? `Pedestrians, ${l.name.toLowerCase()}` : l.name}</th><th className="num">{none ? '–' : number(l.total)}</th></tr></thead>
                <tbody>
                  {l.directions.map((way) => (
                    <tr key={way.name}><td className="break-words">{way.name}</td><td className="num font-semibold">{none ? '–' : number(way.count)}</td></tr>
                  ))}
                </tbody>
              </table>
            ))}
          </div>
        </section>
      </div>

      {coverage.slow_minutes > 0 && (
        <p className="card">▲ In {coverage.slow_minutes} minutes, fewer than 15 frames per second were counted. Fast vehicles may be missing.</p>
      )}

      {data.buckets.length > 0 && (
        <TrafficChart title={`${what} by ${isFile ? 'minute' : 'hour'}`} rows={data.buckets} series={series} by={isFile ? 'minute' : 'hour'} />
      )}
      {!data.day && data.by_day.length > 1 && (
        <TrafficChart title={`${what} by day`} rows={data.by_day} series={series} by="day" />
      )}

      <div className="grid gap-4 lg:grid-cols-2 items-start">
        <section className="card overflow-x-auto">
          <h2 className="font-semibold">Vehicle types</h2>
          <p className="text-soft text-sm mb-2">Approximate. Autorickshaws are usually in auto/truck.</p>
          <table>
            <thead>
              <tr>
                <th>Type</th>
                <th className="num">{roads.length > 1 ? 'All, once' : 'All'}</th>
                {roads.flatMap((road) => road.directions.map((way) => (
                  <th key={road.name + way.name} className="num">{roads.length > 1 && <>{road.name}<br /></>}{way.name}</th>
                )))}
              </tr>
            </thead>
            <tbody>
              {data.classes.map((c) => (
                <tr key={c.name}>
                  <td>{c.name}</td>
                  <td className="num font-semibold">{none ? '–' : number(c.overall)}</td>
                  {c.lines.flat().map((n, i) => <td key={i} className="num">{none ? '–' : number(n)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </section>
        <section className="card overflow-x-auto">
          <h2 className="font-semibold">Missing time</h2>
          {data.gap_count === 0 && <p className="text-soft text-sm mt-1">Nothing is missing in this period.</p>}
          {data.gap_count > 0 && (
            <>
              <p className="text-soft text-sm mb-2">
                Traffic is unknown here, not zero. {data.gap_count > data.gaps.length ? `Latest ${data.gaps.length} of ${data.gap_count}.` : ''}
              </p>
              <div className="max-h-72 overflow-y-auto">
                <table>
                  <thead><tr><th>From</th><th>Length</th><th>Reason</th></tr></thead>
                  <tbody>
                    {data.gaps.map((gap) => (
                      <tr key={gap.from + gap.reason}>
                        <td className="tabular-nums whitespace-nowrap">{gap.from}</td>
                        <td className="whitespace-nowrap">{duration(gap.seconds)}</td>
                        <td>{gap.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </section>
      </div>
    </>
  )
}

function Figure({ label, value, note }) {
  return (
    <div className="min-w-0">
      <dt className="text-soft text-sm">{label}</dt>
      <dd className="text-xl font-semibold">{value}</dd>
      {note && <dd className="text-soft text-sm">{note}</dd>}
    </div>
  )
}

function Files({ data, day, backups }) {
  const [message, setMessage] = useState('')
  const base = `/api/surveys/${data.survey.id}`
  const has = (kind) => data.lines.some((line) => line.kind === kind)
  async function backup() {
    setMessage('Saving a copy.')
    try {
      const { file } = await call('/api/backup', {})
      setMessage(`Saved ${file} in the TrafficLens folder.`)
    } catch (error) {
      setMessage(error.message)
    }
  }
  return (
    <section className="card">
      <h2 className="font-semibold">Save results</h2>
      <p className="text-soft text-sm">CSV files open in Excel and have one row per minute, for the whole period.</p>
      <div className="flex flex-wrap gap-3 mt-3">
        <a className="button" href={`${base}/report.pdf${day ? `?day=${day}` : ''}`}>PDF report</a>
        {has('vehicle') && <a className="button" href={`${base}/vehicles.csv`}>Vehicles CSV</a>}
        {has('pedestrian') && <a className="button" href={`${base}/pedestrians.csv`}>Pedestrians CSV</a>}
        {data.gap_count > 0 && <a className="button" href={`${base}/gaps.csv`}>Missing time CSV</a>}
        {backups && <button className="button" onClick={backup}>Back up everything</button>}
      </div>
      <p role="status" className="text-sm mt-2 empty:hidden">{message}</p>
    </section>
  )
}
