import { useState } from 'react'

// One source's highest reading in each year, with the trigger level drawn on it.
// Years that reach the level are blue; a missing year is a gap, never a zero.
const HEIGHT = 150

export default function PeaksChart({ years, threshold, unit, label }) {
  const [hover, setHover] = useState(null)
  if (!years.length) return <p className="text-sm text-[var(--wkb-ink-muted)]">This station has no history.</p>

  const first = years[0].year
  const last = years[years.length - 1].year
  const byYear = new Map(years.map(y => [y.year, y]))
  const span = Array.from({ length: last - first + 1 }, (_, i) => first + i)
  const record = years.reduce((a, b) => (b.value > a.value ? b : a))
  const level = Number(threshold) || 0
  const max = Math.max(record.value * 1.15, 1)
  const reached = years.filter(y => level > 0 && y.value >= level).length
  const shown = hover && byYear.get(hover)
  const decades = span.filter(y => y % 10 === 0)
  const x = year => ((year - first + 0.5) / span.length) * 100

  return (
    <figure>
      <div className="flex justify-between gap-4 text-xs text-[var(--wkb-ink-muted)] mb-2">
        <span>Highest reading each year, {unit}</span>
        <span className="wkb-tabular text-[var(--wkb-ink)]" aria-live="polite">
          {shown ? `${shown.date}: ${shown.value} ${unit}` : `Record ${record.value} ${unit}, ${record.date}`}
        </span>
      </div>
      <div className="mr-12">
      <div className="relative border-b border-[var(--wkb-hairline)]" style={{ height: HEIGHT }} onMouseLeave={() => setHover(null)}
        role="img" aria-label={`${label}: ${reached} of ${years.length} years reached ${threshold || 'no level'} ${unit}. Record ${record.value} in ${record.year}.`}>
        <div className="absolute inset-0 flex items-end gap-[2px]">
          {span.map(year => {
            const y = byYear.get(year)
            const hit = y && level > 0 && y.value >= level
            return (
              <div key={year} className="flex-1 h-full flex items-end" onMouseEnter={() => setHover(year)}>
                {y && (
                  <div className="w-full rounded-t-[2px]" style={{
                    height: `${Math.max(0, (y.value / max) * 100)}%`,
                    background: hit ? 'var(--wkb-blue)' : hover === year ? 'rgba(20,26,46,0.45)' : 'rgba(20,26,46,0.20)',
                  }} />
                )}
              </div>
            )
          })}
        </div>
        {level > 0 && (
          <div className="absolute inset-x-0 border-t border-dashed border-[var(--wkb-ink)] pointer-events-none"
            style={{ bottom: `${Math.min(100, (level / max) * 100)}%` }}>
            <span className="absolute left-full ml-1.5 -translate-y-1/2 whitespace-nowrap text-xs wkb-tabular text-[var(--wkb-ink)]">
              {threshold} {unit}
            </span>
          </div>
        )}
      </div>
      <div className="relative h-4 mt-1 text-[11px] wkb-tabular text-[var(--wkb-ink-muted)]" aria-hidden>
        {decades.map(d => <span key={d} className="absolute -translate-x-1/2" style={{ left: `${x(d)}%` }}>{d}</span>)}
      </div>
      </div>
      <figcaption className="mt-2 text-sm text-[var(--wkb-ink)]">
        On its own, this station reached the level in <strong className="wkb-tabular">{reached}</strong> of {years.length} years.
      </figcaption>
      <details className="mt-1 text-xs text-[var(--wkb-ink-muted)]">
        <summary className="cursor-pointer">Show the numbers</summary>
        <div className="mt-2 max-h-48 overflow-y-auto">
          <table className="wkb-tabular">
            <thead><tr><th className="text-left font-medium pr-6">Date</th><th className="text-right font-medium">{unit}</th></tr></thead>
            <tbody>{[...years].sort((a, b) => b.value - a.value).map(y => <tr key={y.year}><td className="pr-6">{y.date}</td><td className="text-right">{y.value}</td></tr>)}</tbody>
          </table>
        </div>
      </details>
    </figure>
  )
}
