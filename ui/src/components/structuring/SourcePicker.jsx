import { useId, useState } from 'react'
import { MAX_LEGS } from '../../lib/structuring'
import { INPUT, Label, Note } from './ui'

const SEARCH_LIMIT = 8

export default function SourcePicker({ products, product, spec, onProduct, onToggle }) {
  const [locationId, setLocationId] = useState('')
  const [query, setQuery] = useState('')
  const id = useId()

  const location = product.locations.find(l => l.id === locationId) ?? product.locations[0]
  const byId = new Map(product.sources.map(s => [s.id, s]))
  const picked = new Set(spec.legs.map(l => l.source_id))
  const full = picked.size >= MAX_LEGS

  const words = query.toLowerCase().split(/\s+/).filter(Boolean)
  const matches = words.length
    ? product.sources.filter(s => words.every(w => `${s.name} ${s.region} ${s.id}`.toLowerCase().includes(w)))
    : []
  const inLocation = (location?.source_ids ?? []).map(i => byId.get(i)).filter(Boolean)
  // Picked sources that aren't in the list above must stay visible, so they can be removed.
  const listed = new Set(inLocation.map(s => s.id))
  const others = spec.legs.filter(l => !listed.has(l.source_id))
    .map(l => byId.get(l.source_id) ?? { id: l.source_id, name: l.label, region: '' })

  function Row({ source }) {
    const on = picked.has(source.id)
    const locked = !on && full
    return (
      <label className={`flex items-center gap-3 px-3 py-2.5 text-sm ${locked ? 'opacity-40 cursor-not-allowed' : 'cursor-pointer hover:bg-[var(--wkb-blue-wash)]'}`}>
        <input type="checkbox" checked={on} disabled={locked} onChange={() => onToggle(source)} />
        <span className="text-[var(--wkb-ink)]">{source.name}{source.region && <span className="text-[var(--wkb-ink-muted)]">, {source.region}</span>}</span>
        <span className="ml-auto wkb-mono text-xs text-[var(--wkb-ink-muted)]">{source.id}</span>
      </label>
    )
  }
  const LIST = 'rounded-[10px] border border-[var(--wkb-hairline)] divide-y divide-[var(--wkb-hairline)] overflow-hidden'

  return (
    <div className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <Label htmlFor={`${id}-p`}>Data source</Label>
          <select id={`${id}-p`} className={`${INPUT} w-full`} value={`${product.product_id}@${product.version}`}
            onChange={e => onProduct(products.find(p => `${p.product_id}@${p.version}` === e.target.value))}>
            {products.map(p => <option key={`${p.product_id}@${p.version}`} value={`${p.product_id}@${p.version}`}>{p.name}</option>)}
          </select>
        </div>
        {location && (
          <div>
            <Label htmlFor={`${id}-l`}>Location</Label>
            <select id={`${id}-l`} className={`${INPUT} w-full`} value={location.id} onChange={e => setLocationId(e.target.value)}>
              {product.locations.map(l => <option key={l.id} value={l.id}>{l.name}</option>)}
            </select>
          </div>
        )}
      </div>

      {product.error && <Note tone="error">This data source isn’t reachable, so its stations can’t be listed. {product.error}.</Note>}

      {inLocation.length > 0 && <div className={LIST}>{inLocation.map(s => <Row key={s.id} source={s} />)}</div>}

      {!product.error && (
        <div>
          <Label htmlFor={`${id}-q`}>Or find any of {product.sources.length} stations</Label>
          <input id={`${id}-q`} type="search" className={`${INPUT} w-full`} value={query}
            onChange={e => setQuery(e.target.value)} placeholder="Name, state or station number" />
          {words.length > 0 && (
            <div className={`${LIST} mt-2`}>
              {matches.slice(0, SEARCH_LIMIT).map(s => <Row key={s.id} source={s} />)}
              {matches.length === 0 && <p className="px-3 py-2.5 text-sm text-[var(--wkb-ink-muted)]">No station matches that.</p>}
              {matches.length > SEARCH_LIMIT && <p className="px-3 py-2.5 text-xs text-[var(--wkb-ink-muted)]">{matches.length - SEARCH_LIMIT} more. Keep typing to narrow it down.</p>}
            </div>
          )}
        </div>
      )}

      {others.length > 0 && (
        <div>
          <p className="text-xs text-[var(--wkb-ink-muted)] mb-1.5">Also picked</p>
          <div className={LIST}>{others.map(s => <Row key={s.id} source={s} />)}</div>
        </div>
      )}

      <Note>{picked.size} of {MAX_LEGS} picked.{full ? ' Remove one to pick another.' : ''}</Note>
    </div>
  )
}
