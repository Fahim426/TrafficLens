import { useState } from 'react'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { call, dayName, duration, number, usePolling } from './api.js'

const whole = (value) => (value === null || value === undefined ? '–' : Math.round(value).toLocaleString('en-IN'))
const signed = (value) => (value === null || value === undefined ? '–' : `${value > 0 ? '+' : ''}${value.toFixed(1)}%`)
const clock = (hour) => `${String(hour).padStart(2, '0')}:00`
const TYPES = [['weekday', 'Weekday', 'var(--series-1)'], ['weekend', 'Weekend', 'var(--series-2)']]
const DAY_TYPES = { weekday: 'Weekday', weekend: 'Weekend', special: 'Holiday or special' }
const VERDICTS = { good: '● Within 10%', 'not good': '▲ More than 10% off', 'too few': '○ Too few to judge' }

/** A typical weekday and weekend, how far to trust the counts, and the planned screen. */
export default function SurveyReport({ id, status, allowed }) {
  const report = usePolling(`/api/surveys/${id}/field`, 30)
  const [show, setShow] = useState('vehicles')
  const [error, setError] = useState('')
  const data = report.stale ? null : report.data
  if (!data) return <p className="card" role="status">{report.error ? `▲ ${report.error.message}` : 'Working out the report.'}</p>

  async function send(path, body = {}) {
    setError('')
    try {
      await call(path, body)
      await report.reload()
      return true
    } catch (problem) {
      setError(problem.message)
      return false
    }
  }
  const { monitoring, measures, accuracy } = data
  const measure = measures.find((m) => m.key === show) ?? measures[0]
  const peak = (found) => (found ? `${clock(found[1])}, ${whole(found[0])}` : '–')

  return (
    <div className="flex flex-col gap-4">
      {error && <p role="alert" className="card font-medium">▲ {error}</p>}
      {data.notes.length > 0 && (
        <section className="card">
          {data.notes.map((note) => <p key={note}>{note}</p>)}
        </section>
      )}

      <section className="card">
        <h2 className="font-semibold">Monitoring time</h2>
        <dl className="grid grid-cols-2 sm:grid-cols-4 gap-3 mt-2">
          {[['Valid full hours', `${monitoring.valid_hours} of ${monitoring.full_hours}`], ['With video', duration(monitoring.covered)],
            ['Downtime', duration(monitoring.missing)],
            ['Valid days', `${data.valid_days.weekday} weekdays, ${data.valid_days.weekend} weekend`]].map(([label, value]) => (
              <div key={label} className="min-w-0"><dt className="text-soft text-sm">{label}</dt><dd className="font-semibold">{value}</dd></div>
          ))}
        </dl>
        {monitoring.reasons.length > 0 && (
          <ul className="mt-3 text-sm">
            {monitoring.reasons.map((r) => <li key={r.reason}>{r.reason}: {duration(r.seconds)}, {r.count} {r.count === 1 ? 'time' : 'times'}</li>)}
          </ul>
        )}
        <p className="text-soft text-sm mt-3">A valid hour has at least 95% of its video and 15 frames per second. Averages use only valid hours. Traffic during downtime is unknown, not zero.</p>
      </section>

      <section className="card">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <h2 className="font-semibold">Average by hour of the day</h2>
          <label className="min-w-0">
            <span className="sr-only">Count to show</span>
            <select className="field w-full" value={measure.key} onChange={(event) => setShow(event.target.value)}>
              {measures.map((m) => <option key={m.key} value={m.key}>{m.name}</option>)}
            </select>
          </label>
        </div>
        <HourChart measure={measure} />
      </section>

      <section className="card overflow-x-auto">
        <h2 className="font-semibold">Weekdays and weekends</h2>
        <p className="text-soft text-sm mb-2">
          {data.matching_hours.length === 24 ? 'Averages for a full day.' : `Averages over the ${data.matching_hours.length} hours of the day that have valid data for both.`} Holidays are left out.
        </p>
        <table>
          <thead><tr><th>Count</th><th className="num">Weekday</th><th className="num">Weekend</th><th className="num">Difference</th></tr></thead>
          <tbody>
            {measures.map((m) => (
              <tr key={m.key}><td>{m.name}</td><td className="num">{whole(m.matching.weekday)}</td><td className="num">{whole(m.matching.weekend)}</td><td className="num">{signed(m.matching.change)}</td></tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="card overflow-x-auto">
        <h2 className="font-semibold">Busiest hours</h2>
        <table className="mt-2">
          <thead><tr><th>Count</th><th>Average weekday</th><th>Average weekend</th><th>Highest single hour</th></tr></thead>
          <tbody>
            {measures.map((m) => (
              <tr key={m.key}>
                <td>{m.name}</td><td>{peak(m.peak.weekday)}</td><td>{peak(m.peak.weekend)}</td>
                <td>{m.highest ? `${dayName(m.highest[1])}, ${clock(m.highest[2])}, ${whole(m.highest[0])}` : '–'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <Days days={data.days} allowed={allowed} send={send} />
      <Accuracy data={accuracy} status={status} allowed={allowed} send={send} />
      <Screen key={id} data={data.visibility} measures={measures} allowed={allowed} save={(site) => send(`/api/surveys/${id}/site`, site)} />

      <section className="card">
        <a className="button" href={`/api/surveys/${id}/field.pdf`}>Survey report PDF</a>
        <p className="text-soft text-sm mt-3">This report is about passing traffic. It never shows how many people saw an advertisement.</p>
      </section>
    </div>
  )
}

function HourChart({ measure }) {
  const rows = Array.from({ length: 24 }, (_, hour) => ({ hour, weekday: measure.hours.weekday[hour], weekend: measure.hours.weekend[hour] }))
  if (rows.every((r) => r.weekday === null && r.weekend === null)) {
    return <p className="mt-3">No valid full hour yet. The first one appears after a whole clock hour of counting.</p>
  }
  function Readout({ active, payload }) {
    const row = active && payload?.[0]?.payload
    if (!row) return null
    return (
      <div className="bg-card border border-axis rounded-md px-3 py-2 text-sm shadow-sm">
        <p className="text-soft">{clock(row.hour)} to {clock((row.hour + 1) % 24)}</p>
        {TYPES.map(([key, name, color]) => (
          <p key={key} className="flex items-center gap-2">
            <span className="w-3 h-0.5" style={{ background: color }} />
            <strong>{row[key] === null ? 'No valid data' : whole(row[key])}</strong> <span className="text-soft">{name}</span>
          </p>
        ))}
      </div>
    )
  }
  return (
    <>
      <ul className="flex gap-5 text-sm text-soft mt-2">
        {TYPES.map(([key, name, color]) => (
          <li key={key} className="flex items-center gap-2"><span className="w-3 h-0.5" style={{ background: color }} />{name}</li>
        ))}
      </ul>
      <div className="h-64 mt-3" role="img" aria-label={`${measure.name}, average by hour. The same figures are in the table below.`}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={rows} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--line)" />
            <XAxis dataKey="hour" tickFormatter={clock} minTickGap={18} tickLine={false} stroke="var(--axis)" tick={{ fill: 'var(--soft)', fontSize: 12 }} />
            <YAxis width={44} tickLine={false} axisLine={false} tick={{ fill: 'var(--soft)', fontSize: 12 }} tickFormatter={number} allowDecimals={false} />
            <Tooltip content={<Readout />} cursor={{ stroke: 'var(--axis)' }} isAnimationActive={false} />
            {TYPES.map(([key, name, color]) => (
              <Line key={key} dataKey={key} name={name} stroke={color} strokeWidth={2} isAnimationActive={false}
                dot={{ r: 2.5, fill: color, strokeWidth: 0 }} activeDot={{ r: 5, stroke: 'var(--card)', strokeWidth: 2 }} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <details className="mt-2">
        <summary className="text-sm text-soft">Show as a table</summary>
        <table className="text-sm mt-2">
          <thead><tr><th>Hour</th><th className="num">Weekday</th><th className="num">Weekend</th></tr></thead>
          <tbody>{rows.map((r) => <tr key={r.hour}><td>{clock(r.hour)}</td><td className="num">{whole(r.weekday)}</td><td className="num">{whole(r.weekend)}</td></tr>)}</tbody>
        </table>
      </details>
    </>
  )
}

function Days({ days, allowed, send }) {
  const [day, setDay] = useState('')
  const [note, setNote] = useState('')
  const mark = (which, kind, text = '') => send('/api/days', { day: which, kind, note: text })
  return (
    <section className="card">
      <h2 className="font-semibold">Each day</h2>
      <p className="text-soft text-sm">Kerala public holidays are marked by themselves. Mark other unusual days too, such as a hartal, an election or a temple festival. Marked days are kept out of the averages.</p>
      <div className="overflow-auto max-h-96 mt-2">
        <table>
          <thead><tr><th>Day</th><th>Kind of day</th><th className="num">Valid hours</th><th className="num">Vehicles</th><th className="num">Pedestrians</th>{allowed && <th />}</tr></thead>
          <tbody>
            {days.map((d) => (
              <tr key={d.day}>
                <td className="whitespace-nowrap">{dayName(d.day)}</td>
                <td>{DAY_TYPES[d.type]}{d.note && `: ${d.note}`}</td>
                <td className="num">{d.valid_hours}</td><td className="num">{number(d.vehicles)}</td><td className="num">{number(d.pedestrians)}</td>
                {allowed && (
                  <td className="num whitespace-nowrap">
                    {d.marked && <button className="underline" onClick={() => mark(d.day, 'official')}>Remove mark</button>}
                    {!d.marked && d.official && <button className="underline" onClick={() => mark(d.day, 'normal')}>Was a normal day</button>}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {allowed && days.length > 0 && (
        <form className="mt-4 flex flex-wrap items-end gap-3" onSubmit={async (event) => {
          event.preventDefault()
          if (await mark(day || days[0].day, 'special', note)) setNote('')
        }}>
          <label><span className="block text-soft text-sm mb-1">Day</span>
            <select className="field" value={day || days[0].day} onChange={(event) => setDay(event.target.value)}>
              {days.map((d) => <option key={d.day} value={d.day}>{dayName(d.day)}</option>)}
            </select>
          </label>
          <label className="grow basis-48 max-w-sm"><span className="block text-soft text-sm mb-1">Why it was unusual</span>
            <input className="field w-full" value={note} maxLength={80} required placeholder="Hartal" onChange={(event) => setNote(event.target.value)} />
          </label>
          <button className="button">Mark this day</button>
        </form>
      )}
    </section>
  )
}

function Accuracy({ data, status, allowed, send }) {
  const [open, setOpen] = useState(null)
  const recording = status?.recording
  return (
    <section className="card">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-semibold">Accuracy check</h2>
        {allowed && status?.state === 'counting' && !recording && (
          <button className="button" onClick={() =>
            window.confirm('Record video of the road for 10 minutes? It stays on the laptop and is deleted after 7 days. Counting carries on.') && send('/api/clip')}>
            Record a 10-minute check clip
          </button>
        )}
        {recording && <p role="status">● Recording a check clip. Counting carries on.</p>}
      </div>
      <p className="text-soft text-sm mt-1">Watch a clip on the laptop, in the recordings folder, and count what crosses each line. Type your numbers here. The app shows its own count after you save, so that it cannot influence you.</p>

      {data.clips.length > 0 && (
        <ul className="mt-3 flex flex-col">
          {data.clips.map((clip) => (
            <li key={clip.id} className="border-t border-line py-3">
              <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
                <p className="min-w-0"><span className="break-all">{clip.clip}</span> <span className="text-soft">{clip.minutes} min, {clip.condition ?? 'not counted yet'}</span></p>
                {allowed && <button className="underline" onClick={() => setOpen(open === clip.id ? null : clip.id)}>{open === clip.id ? 'Close' : clip.hand ? 'Change' : 'Type hand counts'}</button>}
              </div>
              {open === clip.id && <HandCount clip={clip} classes={data.classes} save={async (body) => (await send(`/api/checks/${clip.id}`, body)) && setOpen(null)} />}
            </li>
          ))}
        </ul>
      )}

      {data.results.length > 0 && (
        <div className="overflow-x-auto mt-3">
          <table>
            <thead><tr><th>Condition</th><th>Line and direction</th><th className="num">By hand</th><th className="num">App</th><th className="num">Difference</th><th>Result</th></tr></thead>
            <tbody>
              {data.results.map((r) => (
                <tr key={[r.condition, r.kind, r.line, r.direction].join()}>
                  <td>{r.condition}</td><td>{r.kind === 'pedestrian' && 'Pedestrians, '}{r.line}: {r.direction}</td>
                  <td className="num">{number(r.hand)}</td><td className="num">{number(r.app)}</td><td className="num">{signed(r.change)}</td>
                  <td className="whitespace-nowrap">{VERDICTS[r.verdict]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data.missing.length > 0 && <p className="mt-3">Not checked yet: {data.missing.join(', ')}. Accuracy then is unknown.</p>}
      <p className="text-soft text-sm mt-1">Aim for 200 vehicles in each direction, for each condition. Several clips add up.</p>

      <h3 className="font-semibold mt-4">Vehicle types, main road</h3>
      <ul className="mt-1 grid gap-x-6 sm:grid-cols-2">
        {data.classes.map((c) => (
          <li key={c.key}>{c.name}: {c.verified ? `verified, ${signed(c.change)}` : `not verified${c.hand ? ` (${c.hand} by hand, ${signed(c.change)})` : ''}`}</li>
        ))}
      </ul>
    </section>
  )
}

const typed = (text) => (text === '' ? null : Number(text))
const shown = (value) => (value === null || value === undefined ? '' : String(value))

function HandCount({ clip, classes, save }) {
  const [condition, setCondition] = useState(clip.condition ?? '')
  const [lines, setLines] = useState(clip.lines.map((line, i) => line.directions.map((_, j) => shown(clip.hand?.lines[i][j]))))
  const [types, setTypes] = useState(Object.fromEntries(classes.map((c) => [c.key, shown(clip.hand?.classes[c.key])])))
  const box = (value, change, label) => (
    <label key={label} className="flex items-center justify-between gap-3">
      <span className="min-w-0 break-words">{label}</span>
      <input className="field w-24 shrink-0 text-right" type="number" inputMode="numeric" min="0" step="1" value={value} onChange={(event) => change(event.target.value)} />
    </label>
  )
  return (
    <form className="mt-3 flex flex-col gap-4" onSubmit={(event) => {
      event.preventDefault()
      save({ condition, lines: lines.map((l) => l.map(typed)), classes: Object.fromEntries(Object.entries(types).map(([k, v]) => [k, typed(v)])) })
    }}>
      <label className="max-w-xs"><span className="block text-soft text-sm mb-1">Light and weather in the clip</span>
        <select className="field w-full" value={condition} required onChange={(event) => setCondition(event.target.value)}>
          <option value="">Choose</option>
          {['daylight', 'dusk', 'night', 'rain'].map((c) => <option key={c}>{c}</option>)}
        </select>
      </label>
      <div className="grid gap-x-8 gap-y-4 sm:grid-cols-2">
        {clip.lines.map((line, i) => (
          <fieldset key={line.kind + line.name} className="flex flex-col gap-2 min-w-0">
            <legend className="font-medium mb-1">{line.kind === 'pedestrian' && 'Pedestrians, '}{line.name}</legend>
            {line.directions.map((name, j) => box(lines[i][j], (v) => setLines(lines.map((l, a) => (a === i ? l.map((old, b) => (b === j ? v : old)) : l))), name))}
          </fieldset>
        ))}
        <fieldset className="flex flex-col gap-2 min-w-0">
          <legend className="font-medium mb-1">Types on the main road, both directions</legend>
          {classes.map((c) => box(types[c.key], (v) => setTypes({ ...types, [c.key]: v }), c.name))}
        </fieldset>
      </div>
      <p className="text-soft text-sm">Leave a box empty if you did not count it. Type 0 only if you counted and saw none. Autorickshaws go in auto/truck.</p>
      <button className="button primary self-start">Save hand counts</button>
    </form>
  )
}

function Screen({ data, measures, allowed, save }) {
  const { site, seconds, passing } = data
  const [form, setForm] = useState({
    direction: site.direction ?? '', opens: shown(site.opens), closes: shown(site.closes), distance: shown(site.distance),
    distance_how: site.distance_how ?? '', speed: shown(site.speed), speed_how: site.speed_how ?? '',
  })
  const [message, setMessage] = useState('')
  const field = (name) => ({ value: form[name], onChange: (event) => { setForm({ ...form, [name]: event.target.value }); setMessage('') } })
  return (
    <section className="card">
      <h2 className="font-semibold">The planned screen</h2>
      <dl className="grid gap-3 sm:grid-cols-2 mt-2">
        <div><dt className="text-soft text-sm">Potential visibility time, for one vehicle</dt>
          <dd className="text-xl font-semibold">{seconds === null ? 'Unavailable' : `${seconds} seconds`}</dd>
          <dd className="text-soft text-sm">{seconds === null ? 'Needs a measured distance and a speed, and how you found each.' : `${site.distance} m at ${site.speed} km/h, without stopping`}</dd>
        </div>
        <div><dt className="text-soft text-sm">Passing in the chosen direction while the screen is on</dt>
          <dd className="text-xl font-semibold">{passing ? `${whole(passing.weekday)} weekday, ${whole(passing.weekend)} weekend` : 'Unavailable'}</dd>
          <dd className="text-soft text-sm">{passing ? `${passing.name}, ${passing.hours} hours a day. A dash means some hours have no valid data.` : 'Needs a direction and the hours the screen is on.'}</dd>
        </div>
      </dl>
      <p className="mt-3">These are not advertisement views.</p>
      {allowed && (
        <details className="mt-3">
          <summary>Change these facts</summary>
          <form className="mt-3 grid gap-3 sm:grid-cols-2" onSubmit={async (event) => {
            event.preventDefault()
            const done = await save({ ...form, direction: form.direction || null, opens: typed(form.opens), closes: typed(form.closes), distance: typed(form.distance), speed: typed(form.speed) })
            setMessage(done ? 'Saved.' : '')
          }}>
            <label className="sm:col-span-2"><span className="block text-soft text-sm mb-1">Direction that faces the screen</span>
              <select className="field w-full" {...field('direction')}><option value="">Not chosen</option>
                {measures.slice(1).filter((m) => m.kind === 'vehicle').map((m) => <option key={m.key} value={m.key}>{m.name}</option>)}
              </select></label>
            <label><span className="block text-soft text-sm mb-1">Screen on from</span>
              <select className="field w-full" {...field('opens')}><option value="">Not chosen</option>{Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{clock(h)}</option>)}</select></label>
            <label><span className="block text-soft text-sm mb-1">Until</span>
              <select className="field w-full" {...field('closes')}><option value="">Not chosen</option>{Array.from({ length: 24 }, (_, h) => <option key={h} value={h + 1}>{clock(h + 1)}</option>)}</select></label>
            <label><span className="block text-soft text-sm mb-1">Distance the screen can be seen, metres</span>
              <input className="field w-full" type="number" min="1" max="1000" step="any" {...field('distance')} /></label>
            <label><span className="block text-soft text-sm mb-1">How you measured it</span>
              <input className="field w-full" maxLength={200} placeholder="Measuring wheel, 3 January" {...field('distance_how')} /></label>
            <label><span className="block text-soft text-sm mb-1">Usual speed there, km/h</span>
              <input className="field w-full" type="number" min="1" max="150" step="any" {...field('speed')} /></label>
            <label><span className="block text-soft text-sm mb-1">How you know the speed</span>
              <input className="field w-full" maxLength={200} placeholder="Timed 30 vehicles over 50 m" {...field('speed_how')} /></label>
            <div className="flex items-center gap-3"><button className="button primary">Save</button><span role="status">{message}</span></div>
          </form>
        </details>
      )}
    </section>
  )
}
