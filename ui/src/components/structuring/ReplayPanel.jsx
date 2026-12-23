import { Note } from './ui'

const pct = v => `${Math.round(v / 1e7)}%`
const years = n => `${n} ${n === 1 ? 'year' : 'years'}`

/** One line that follows the draft across every tab. */
export function ReplaySummary({ replay, loadingLabel }) {
  const { result, error, loading, problems } = replay
  let text
  if (loadingLabel) text = `Loading history for ${loadingLabel}. This can take up to 20 seconds.`
  else if (problems.length) text = problems[0]
  else if (error) text = `Couldn’t replay this deal: ${error}`
  else if (!result) text = 'Replaying history. The first time takes up to 20 seconds per station.'
  else if (!result.years_paid.length) text = `Would not have paid since ${result.from.slice(0, 4)}.`
  else text = `Would have paid in ${years(result.years_paid.length)} since ${result.from.slice(0, 4)}, about 1 in ${Math.round(result.one_year_in)}.`
  return (
    <p aria-live="polite" className={`text-sm ${error && !problems.length ? 'text-red-700' : 'text-[var(--wkb-ink)]'} ${loading && result ? 'opacity-50' : ''}`}>{text}</p>
  )
}

function Events({ title, events, empty }) {
  return (
    <div>
      <h4 className="text-sm font-medium text-[var(--wkb-ink)] mb-2">{title}</h4>
      {events.length === 0 ? <Note>{empty}</Note> : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm wkb-tabular">
            <thead>
              <tr className="text-xs text-[var(--wkb-ink-muted)] border-b border-[var(--wkb-hairline)]">
                <th className="text-left font-normal py-2 pr-4">Date</th>
                {events[0].legs.map(l => <th key={l.source_id} className="text-right font-normal py-2 px-4">{l.label}</th>)}
                <th className="text-right font-normal py-2 pl-4">Of trigger</th>
              </tr>
            </thead>
            <tbody>
              {events.map(e => (
                <tr key={e.date} className="border-b border-[var(--wkb-hairline)]">
                  <td className="py-2 pr-4 whitespace-nowrap">{e.date}</td>
                  {e.legs.map(l => <td key={l.source_id} className="text-right py-2 px-4">{l.peak ? l.peak.value : 'No data'}</td>)}
                  <td className="text-right py-2 pl-4">{pct(e.value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

const MAX_PAYOUTS = 12

export default function ReplayPanel({ replay }) {
  const { result: r, loading, problems, error } = replay
  if (problems.length || error || !r) return <Note>The replay appears here once the trigger is complete.</Note>
  return (
    <div className={`space-y-8 transition-opacity ${loading ? 'opacity-50' : ''}`}>
      <div>
        <p className="text-3xl font-semibold text-[var(--wkb-ink)]">
          {r.years_paid.length ? `1 year in ${Math.round(r.one_year_in)}` : 'Never paid'}
        </p>
        <p className="text-sm text-[var(--wkb-ink-muted)] mt-1 max-w-xl">
          {r.from} to {r.to}, {r.years_replayed} years.
          {r.years_paid.length > 0 && ` Paid in ${r.years_paid.join(', ')}.`} This counts past events. It is not a modeled expected loss.
        </p>
        {r.warnings.map(w => <p key={w} className="text-sm text-amber-800 mt-2">{w}.</p>)}
      </div>

      <Events title={r.payouts.length > MAX_PAYOUTS ? `Largest ${MAX_PAYOUTS} of ${r.payouts.length} payouts` : 'Payouts'}
        events={r.payouts.slice(0, MAX_PAYOUTS)} empty="No event reached the trigger." />
      <Events title="Closest misses" events={r.closest_misses} empty="Nothing else came close." />

      {r.legs.length > 1 && (
        <div>
          <h4 className="text-sm font-medium text-[var(--wkb-ink)] mb-2">What each station adds</h4>
          <ul className="space-y-1.5 text-sm text-[var(--wkb-ink-muted)]">
            {r.legs.map(l => {
              const n = l.years_paid_without_this_leg.length
              return (
                <li key={l.source_id}>
                  <span className="text-[var(--wkb-ink)]">{l.label}:</span>{' '}
                  {n === r.years_paid.length ? 'without it, the deal pays in the same number of years.' : `without it, the deal pays in ${years(n)} instead of ${r.years_paid.length}.`}
                </li>
              )
            })}
          </ul>
        </div>
      )}
    </div>
  )
}
