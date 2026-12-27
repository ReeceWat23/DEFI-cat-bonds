import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { listLiveDeals } from '../../lib/structuring'
import { GhostButton } from '../build-bond/primitives'
import { Note, Tag } from './ui'

// Every deployed API deal, read live from its chain (DEAL 011/PLAN.md §7.10,
// item 1). What the monitor sees, without a terminal.

const NETWORKS = { 'eip155:84532': 'Base Sepolia', 'eip155:8453': 'Base' }
const STATUS_LABEL = {
  funding: 'Funding', subscription: 'Subscription', active: 'Active',
  in_review: 'In review', triggered: 'Paid out', matured: 'Matured',
}
const networkName = n => NETWORKS[n] ?? (n.startsWith('eip155:31337') ? 'Local' : n)

function ago(seconds) {
  const s = Math.abs(seconds)
  const text = s < 3600 ? `${Math.round(s / 60)} min` : s < 2 * 86400 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} days`
  return seconds >= 0 ? `${text} ago` : `in ${text}`
}
const date = ts => new Date(ts * 1000).toISOString().slice(0, 10)
const score = v => (v / 1e9).toFixed(2)

function Gauges({ legs }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm wkb-tabular">
        <thead>
          <tr className="text-xs text-[var(--wkb-ink-muted)] border-b border-[var(--wkb-hairline)]">
            <th className="text-left font-normal py-2 pr-4">Gauge</th>
            <th className="text-right font-normal py-2 px-2 sm:px-4">Peak<span className="hidden sm:inline"> this term</span></th>
            <th className="text-right font-normal py-2 px-2 sm:px-4">Trigger</th>
            <th className="text-right font-normal py-2 pl-2 sm:pl-4"><span className="sm:hidden">%</span><span className="hidden sm:inline">Of trigger</span></th>
          </tr>
        </thead>
        <tbody>
          {legs.map(l => {
            const peak = l.peak ? Number(l.peak.value) : null
            const pct = peak === null ? null : Math.round((peak / Number(l.threshold)) * 100)
            return (
              <tr key={l.source_id} className="border-b border-[var(--wkb-hairline)]">
                <td className="py-2 pr-2 sm:pr-4">{l.label} <span className="hidden sm:inline wkb-mono text-xs text-[var(--wkb-ink-muted)]">{l.source_id}</span></td>
                <td className="text-right py-2 px-2 sm:px-4 whitespace-nowrap" title={l.peak ? `on ${l.peak.time.slice(0, 10)}, ${l.peak.quality}` : undefined}>
                  {l.offline ? 'No readings' : peak === null ? '–' : `${l.peak.value} ${l.units_label}`}
                </td>
                <td className="text-right py-2 px-2 sm:px-4 whitespace-nowrap">{l.threshold} {l.units_label}</td>
                <td className={`text-right py-2 pl-2 sm:pl-4 whitespace-nowrap ${pct >= 100 ? 'font-semibold text-[var(--wkb-ink)]' : ''}`}>{pct === null ? '–' : `${pct}%`}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function Deal({ d }) {
  const now = d.chain_time
  const latest = d.latest
  return (
    <li className="rounded-[10px] border border-[var(--wkb-hairline)] p-5 space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="font-medium text-[var(--wkb-ink)]">{d.name}</p>
          <p className="text-xs text-[var(--wkb-ink-muted)] mt-1">
            {networkName(d.network)}{d.product && ` · ${d.product.name}`}{d.cedant && ` · ${d.cedant}`}
          </p>
        </div>
        <Tag status={d.status} label={STATUS_LABEL[d.status] ?? d.status} />
      </div>

      {d.attention.length > 0 && (
        <ul className="space-y-2">
          {d.attention.map(a => (
            <li key={a.text} className={`rounded-[8px] px-3 py-2 text-sm ${a.level === 'action'
              ? 'bg-amber-50 text-amber-900 border border-amber-200'
              : 'border border-[var(--wkb-hairline)] text-[var(--wkb-ink-muted)]'}`}>{a.text}</li>
          ))}
        </ul>
      )}

      <div className="grid gap-4 sm:grid-cols-3 text-sm">
        <div>
          <p className="text-xs text-[var(--wkb-ink-muted)]">Score</p>
          <p className="text-[var(--wkb-ink)] mt-0.5"><span className="text-lg font-semibold wkb-tabular">{latest ? score(latest.value) : '–'}</span> <span className="text-[var(--wkb-ink-muted)]">pays at 1.00</span></p>
        </div>
        <div>
          <p className="text-xs text-[var(--wkb-ink-muted)]">Last report</p>
          <p className={`mt-0.5 ${d.stale ? 'text-red-700' : 'text-[var(--wkb-ink)]'}`}>
            {latest ? `${ago(now - latest.reported_at)}, #${latest.report_count}` : 'None yet'}
          </p>
          {latest && <p className="text-xs text-[var(--wkb-ink-muted)]">{d.stale ? 'Stale' : `Goes stale ${ago(now - d.stale_at)}`}</p>}
        </div>
        <div>
          <p className="text-xs text-[var(--wkb-ink-muted)]">{d.status === 'in_review' ? 'Review ends' : 'Cover until'}</p>
          <p className="text-[var(--wkb-ink)] mt-0.5">
            {d.status === 'in_review' && d.review ? date(d.review.deadline) : d.maturity ? date(d.maturity) : 'Not active yet'}
          </p>
          <p className="text-xs text-[var(--wkb-ink-muted)]">{Math.round(d.review_window / 86400)}-day review window</p>
        </div>
      </div>

      {d.legs.length > 0 && <Gauges legs={d.legs} />}

      <div className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
        <Link to={`/deal?bond=${d.bond}`} className="underline text-[var(--wkb-ink-muted)] hover:text-[var(--wkb-ink)]">Bond page</Link>
        {d.evidence_url && <a href={d.evidence_url} target="_blank" rel="noreferrer" className="underline text-[var(--wkb-ink-muted)] hover:text-[var(--wkb-ink)]">Latest evidence</a>}
        <span className="wkb-mono text-xs text-[var(--wkb-ink-muted)] self-center" title={d.spec_hash}>terms ID {d.spec_hash.slice(0, 12)}</span>
        <span className="wkb-mono text-xs text-[var(--wkb-ink-muted)] self-center" title={d.bond}>bond {d.bond.slice(0, 8)}…</span>
      </div>
    </li>
  )
}

export default function LiveDeals() {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(fresh => {
    setBusy(true); setError(null)
    listLiveDeals(fresh).then(setData).catch(e => setError(e.message)).finally(() => setBusy(false))
  }, [])
  useEffect(() => { load(false) }, [load])

  if (error) return <div className="space-y-3"><Note tone="error">{error}</Note><GhostButton onClick={() => load(true)}>Try again</GhostButton></div>
  if (!data) return <Note>Reading the deals from their chains…</Note>

  const needs = data.deals.filter(d => d.attention.some(a => a.level === 'action')).length
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-[var(--wkb-ink)]">
          {data.deals.length === 0 ? 'No API deals are deployed yet.'
            : `${data.deals.length} deployed ${data.deals.length === 1 ? 'deal' : 'deals'}${needs ? `, ${needs} needing action` : ''}.`}
        </p>
        <GhostButton onClick={() => load(true)} disabled={busy}>{busy ? 'Reading…' : 'Refresh'}</GhostButton>
      </div>
      {data.deals.length > 0 && <ul className="space-y-4">{data.deals.map(d => <Deal key={`${d.network}:${d.bond}`} d={d} />)}</ul>}
      {data.errors.length > 0 && (
        <div>
          <Note>Couldn’t read {data.errors.length === 1 ? 'one bond' : `${data.errors.length} bonds`}:</Note>
          <ul className="mt-1 list-disc pl-5 text-sm text-[var(--wkb-ink-muted)]">
            {data.errors.map(e => <li key={`${e.network}:${e.bond}`}><span className="wkb-mono text-xs">{e.bond.slice(0, 10)}…</span> {e.error}</li>)}
          </ul>
        </div>
      )}
    </div>
  )
}
