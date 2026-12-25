import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { dayName, duration, number } from './api.js'

const COLORS = ['var(--series-1)', 'var(--series-2)']
const COMPLETE = 99

/** Columns for hours, days or minutes. `series` is [{name, value(row)}], stacked. */
export default function TrafficChart({ title, note, rows, series, by }) {
  const data = rows.map((row) => ({
    ...row,
    key: by === 'hour' ? `${row.day} ${row.label}` : row.label,
    values: series.map((s) => s.value(row)),
  }))
  const several = new Set(rows.map((row) => row.day)).size > 1
  const empty = data.some((row) => row.values[0] === null)
  const partial = data.some((row) => row.percent < COMPLETE && row.values[0] !== null)
  const colors = series.map((_, i) => COLORS[i % COLORS.length])
  const nameOf = (row) => (by === 'day' ? dayName(row.label) : by === 'hour' ? `${dayName(row.day)}, ${row.label}` : `Minute ${row.label}`)
  const tick = (key) => {
    if (by === 'day') return dayName(key).replace(/^\w+ /, '')
    if (by === 'minute') return key
    const [day, time] = key.split(' ')
    return several && time === '00:00' ? dayName(day).replace(/^\w+ /, '') : time
  }

  function Readout({ active, payload }) {
    const row = active && payload?.[0]?.payload
    if (!row) return null
    const known = row.values[0] !== null
    return (
      <div className="bg-card border border-axis rounded-md px-3 py-2 text-sm shadow-sm">
        <p className="text-soft">{nameOf(row)}</p>
        {!known && <p className="font-semibold">No video, so unknown</p>}
        {known && series.map((s, i) => (
          <p key={s.name} className="flex items-center gap-2">
            <span className="w-3 h-0.5" style={{ background: colors[i] }} />
            <strong>{number(row.values[i])}</strong> <span className="text-soft">{s.name}</span>
          </p>
        ))}
        {row.percent < COMPLETE && known && (
          <p className="text-soft">Video for {duration(row.covered)} of {duration(row.expected)}</p>
        )}
      </div>
    )
  }

  // A grey column marks time with no video at all: unknown, not zero.
  const background = (props) =>
    data[props.index]?.values[0] === null
      ? <rect x={props.x} y={props.background?.y ?? props.y} width={props.width} height={props.background?.height ?? props.height} fill="var(--missing)" />
      : null

  return (
    <section className="card">
      <h2 className="font-semibold">{title}</h2>
      {note && <p className="text-soft text-sm">{note}</p>}
      {(series.length > 1 || partial || empty) && (
        <ul className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-soft mt-2">
          {series.length > 1 && series.map((s, i) => (
            <li key={s.name} className="flex items-center gap-2">
              <span className="size-2.5 rounded-xs" style={{ background: colors[i] }} />{s.name}
            </li>
          ))}
          {partial && (
            <li className="flex items-center gap-2">
              <span className="size-2.5 rounded-xs opacity-45" style={{ background: colors[0] }} />Paler: some video missing, count too low
            </li>
          )}
          {empty && (
            <li className="flex items-center gap-2">
              <span className="size-2.5 rounded-xs border border-axis" style={{ background: 'var(--missing)' }} />Grey: no video
            </li>
          )}
        </ul>
      )}
      <div className="h-64 mt-3" role="img" aria-label={`${title}. The same figures are in the table below.`}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 8, right: 4, bottom: 0, left: 0 }} barCategoryGap="15%">
            <CartesianGrid vertical={false} stroke="var(--line)" />
            <XAxis dataKey="key" tickFormatter={tick} minTickGap={18} tickLine={false} stroke="var(--axis)"
              tick={{ fill: 'var(--soft)', fontSize: 12 }} />
            <YAxis allowDecimals={false} width={44} tickLine={false} axisLine={false}
              tick={{ fill: 'var(--soft)', fontSize: 12 }} tickFormatter={number} />
            <Tooltip content={<Readout />} cursor={{ fill: 'var(--line)', opacity: 0.5 }} isAnimationActive={false} />
            {series.map((s, i) => (
              <Bar key={s.name} name={s.name} dataKey={(row) => row.values[i]} stackId="all" maxBarSize={24}
                isAnimationActive={false} background={i === 0 ? background : undefined}
                shape={(props) => <Column {...props} color={colors[i]} last={i === series.length - 1 || !props.payload.values.slice(i + 1).some(Boolean)}
                  first={!props.payload.values.slice(0, i).some(Boolean)} />} />
            ))}
          </BarChart>
        </ResponsiveContainer>
      </div>
      <details className="mt-2">
        <summary className="text-sm text-soft">Show as a table</summary>
        <div className="overflow-auto max-h-80 mt-2">
          <table className="text-sm">
            <thead>
              <tr>
                <th>{by === 'day' ? 'Day' : by === 'hour' ? 'Hour' : 'Minute'}</th>
                {series.map((s) => <th key={s.name} className="num">{s.name}</th>)}
                <th className="num">Video covered</th>
              </tr>
            </thead>
            <tbody>
              {data.map((row) => (
                <tr key={row.key}>
                  <td>{nameOf(row)}</td>
                  {row.values.map((value, i) => <td key={series[i].name} className="num">{number(value)}</td>)}
                  <td className="num">{row.percent}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </section>
  )
}

/** A flat-bottomed column with a rounded top, and a small gap between stacked parts. */
function Column({ x, y, width, height, color, payload, first, last }) {
  if (!height || height <= 0) return null
  const gap = first ? 0 : 2
  const tall = Math.max(1, height - gap)
  const r = last ? Math.min(4, width / 2, tall) : 0
  return (
    <path fill={color} opacity={payload.percent < COMPLETE ? 0.45 : 1}
      d={`M${x},${y + tall}V${y + r}Q${x},${y} ${x + r},${y}H${x + width - r}Q${x + width},${y} ${x + width},${y + r}V${y + tall}Z`} />
  )
}
