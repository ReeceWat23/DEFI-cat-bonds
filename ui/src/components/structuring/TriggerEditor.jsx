import { useEffect, useId, useState } from 'react'
import { loadHistory } from '../../lib/structuring'
import { INPUT, Label, Note } from './ui'
import PeaksChart from './PeaksChart'

function Leg({ leg, product, onChange }) {
  const [years, setYears] = useState(null)
  const [error, setError] = useState(null)
  const id = useId()
  const metric = product.metrics[leg.metric]
  const unit = metric?.units_label ?? leg.units

  useEffect(() => {
    let live = true
    setYears(null); setError(null)
    loadHistory(product, leg).then(y => live && setYears(y)).catch(e => live && setError(e.message))
    return () => { live = false }
  }, [product, leg.source_id, leg.metric])   // eslint-disable-line react-hooks/exhaustive-deps

  const top = years?.length ? Math.ceil(Math.max(...years.map(y => y.value)) * 1.15) : 20
  return (
    <section className="py-6 first:pt-0">
      <div className="flex flex-wrap items-end justify-between gap-3 mb-4">
        <div>
          <h4 className="text-sm font-medium text-[var(--wkb-ink)]">{leg.label}</h4>
          <p className="text-xs text-[var(--wkb-ink-muted)] mt-0.5">{metric?.description}</p>
        </div>
        <div className="flex items-center gap-2 text-sm">
          <label htmlFor={id} className="text-[var(--wkb-ink-muted)]">Pays at</label>
          <input id={id} inputMode="decimal" className={`${INPUT} w-20 text-right wkb-tabular`} value={leg.threshold}
            onChange={e => onChange({ threshold: e.target.value.trim() })} />
          <span className="text-[var(--wkb-ink-muted)]">{unit} or more</span>
        </div>
      </div>
      {years?.length > 0 && (
        <input type="range" aria-label={`${leg.label} level`} className="w-full mb-4 accent-[var(--wkb-ink)]"
          min={0.1} max={top} step={0.1} value={Number(leg.threshold) || 0.1}
          onChange={e => onChange({ threshold: Number(e.target.value).toFixed(1) })} />
      )}
      {error ? <Note tone="error">Couldn’t load the history: {error}</Note>
        : years ? <PeaksChart years={years} threshold={leg.threshold} unit={unit} label={leg.label} />
          : <Note>Loading history. The first time takes up to 20 seconds per station.</Note>}
    </section>
  )
}

function WholeNumber({ id, value, onChange, suffix }) {
  return (
    <div className="flex items-center gap-2 text-sm text-[var(--wkb-ink-muted)]">
      <input id={id} type="number" min={1} step={1} className={`${INPUT} w-24 wkb-tabular`} value={value ?? ''}
        onChange={e => onChange(e.target.value === '' ? null : Number(e.target.value))} />
      {suffix}
    </div>
  )
}

export default function TriggerEditor({ spec, product, onChange }) {
  const id = useId()
  if (!spec.legs.length) return <Note>Pick your sources first, then set a level for each.</Note>
  const setLeg = (i, patch) => onChange({ ...spec, legs: spec.legs.map((l, j) => (j === i ? { ...l, ...patch } : l)) })

  return (
    <div>
      <div className="divide-y divide-[var(--wkb-hairline)]">
        {spec.legs.map((leg, i) => <Leg key={leg.source_id} leg={leg} product={product} onChange={p => setLeg(i, p)} />)}
      </div>

      <div className="grid gap-6 sm:grid-cols-3 border-t border-[var(--wkb-hairline)] pt-6">
        {spec.legs.length > 1 && (
          <div>
            <Label htmlFor={`${id}-c`}>Pays when</Label>
            <select id={`${id}-c`} className={`${INPUT} w-full`} value={spec.combine} onChange={e => onChange({ ...spec, combine: e.target.value })}>
              <option value="all">All reach their level</option>
              <option value="any">Any one reaches its level</option>
            </select>
          </div>
        )}
        {spec.legs.length > 1 && spec.combine === 'all' && (
          <div>
            <Label htmlFor={`${id}-e`}>Within the same event of</Label>
            <WholeNumber id={`${id}-e`} value={spec.event_window_hours} suffix="hours" onChange={v => onChange({ ...spec, event_window_hours: v })} />
          </div>
        )}
        <div>
          <Label htmlFor={`${id}-r`}>Company review before payout</Label>
          <WholeNumber id={`${id}-r`} value={spec.rules.review_window_days} suffix="days" onChange={v => onChange({ ...spec, rules: { ...spec.rules, review_window_days: v } })} />
        </div>
      </div>
    </div>
  )
}
