import { useId, useState } from 'react'
import { draftWithAgent } from '../../lib/structuring'
import { FilledButton, GhostButton } from '../build-bond/primitives'
import { INPUT, Label, Note } from './ui'

// The structuring agent (DEAL 011/PLAN.md §6). It drafts; a person reviews the
// draft in the other tabs and saves it. The replay shown here is our
// evaluator's, run again by the server after the agent finished.

const years = n => `${n} ${n === 1 ? 'year' : 'years'}`

function ReplayLine({ result }) {
  if (result.replay_error) return <Note tone="error">Couldn’t replay it: {result.replay_error}</Note>
  const r = result.replay
  return (
    <p className="text-sm text-[var(--wkb-ink)]">
      {r.years_paid.length
        ? `Our replay: would have paid in ${years(r.years_paid.length)} since ${r.from.slice(0, 4)} (${r.years_paid.join(', ')}), about 1 in ${Math.round(r.one_year_in)}.`
        : `Our replay: would not have paid since ${r.from.slice(0, 4)}.`}
    </p>
  )
}

export default function AgentPanel({ onLoad }) {
  const [brief, setBrief] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [result, setResult] = useState(null)
  const id = useId()

  async function run() {
    setBusy(true); setError(null); setResult(null)
    try { setResult(await draftWithAgent(brief)) } catch (e) { setError(e.message) }
    setBusy(false)
  }

  const labels = Object.fromEntries((result?.spec.legs ?? []).map(l => [l.source_id, l]))

  return (
    <div className="space-y-5">
      <div>
        <Label htmlFor={`${id}-b`}>Describe the exposure and the event to cover, in plain English</Label>
        <textarea
          id={`${id}-b`} rows={5} className={`${INPUT} w-full`} value={brief} onChange={e => setBrief(e.target.value)}
          placeholder="The MTA needs cover for its lower Manhattan tunnels against a storm surge on the scale of Sandy. It should pay only on a genuine catastrophe."
        />
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <FilledButton onClick={run} disabled={busy || !brief.trim()}>{busy ? 'Drafting…' : 'Draft with agent'}</FilledButton>
        {busy && <Note>The agent reads the gauges’ history and replays its draft. This takes a minute or two.</Note>}
      </div>
      <Note>The agent only drafts. It can’t save, approve or deploy anything, and every number it gives comes from our replay.</Note>
      {error && <Note tone="error">{error}</Note>}

      {result && (
        <div className="space-y-4 border-t border-[var(--wkb-hairline)] pt-5">
          <div>
            <h3 className="text-base font-semibold text-[var(--wkb-ink)]">{result.name}</h3>
            <p className="text-xs wkb-mono text-[var(--wkb-ink-muted)] mt-1" title={result.hash}>terms ID {result.hash.slice(0, 12)}</p>
          </div>
          <p className="text-sm text-[var(--wkb-ink)]">{result.summary}</p>
          <ReplayLine result={result} />
          <p className="text-sm text-[var(--wkb-ink-muted)]"><span className="text-[var(--wkb-ink)]">Structure.</span> {result.structure_reason}</p>
          <ul className="space-y-3">
            {result.reasons.map(r => {
              const leg = labels[r.source_id]
              return (
                <li key={r.source_id} className="rounded-[10px] border border-[var(--wkb-hairline)] p-4 text-sm">
                  <p className="font-medium text-[var(--wkb-ink)]">
                    {leg?.label ?? r.source_id} <span className="wkb-mono text-xs text-[var(--wkb-ink-muted)]">{r.source_id}</span>
                    {leg && <span className="float-right wkb-tabular">≥ {leg.threshold} {result.units_label?.[leg.metric] ?? leg.units}</span>}
                  </p>
                  <p className="mt-2 text-[var(--wkb-ink-muted)]"><span className="text-[var(--wkb-ink)]">Gauge.</span> {r.gauge_reason}</p>
                  <p className="mt-1 text-[var(--wkb-ink-muted)]"><span className="text-[var(--wkb-ink)]">Threshold.</span> {r.threshold_reason}</p>
                </li>
              )
            })}
          </ul>
          <div className="flex flex-wrap gap-3">
            <FilledButton onClick={() => onLoad(result)}>Review this draft</FilledButton>
            <GhostButton onClick={run} disabled={busy}>Draft again</GhostButton>
          </div>
        </div>
      )}
    </div>
  )
}
