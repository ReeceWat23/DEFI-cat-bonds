import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { hasAdminKey } from '../../lib/bondRecord'
import { decideDraft, listDrafts } from '../../lib/structuring'
import TriggerDirectory from '../TriggerDirectory'
import { GhostButton } from '../build-bond/primitives'
import { INPUT, Note, SubTabs, Tag } from './ui'

function describe(spec) {
  const join = spec.combine === 'all' ? ' and ' : ' or '
  return spec.legs.map(l => `${l.label} ≥ ${l.threshold}`).join(join)
}

function Draft({ row, onEdit, onDecided }) {
  const [note, setNote] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  async function decide(status) {
    if (!window.confirm(`Mark “${row.name}” as ${status}? This can’t be changed later.`)) return
    setBusy(true); setError(null)
    try { await decideDraft(row.hash, { status, note }); onDecided() } catch (e) { setError(e.message) }
    setBusy(false)
  }
  return (
    <li className="py-5 first:pt-0">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="text-sm font-medium text-[var(--wkb-ink)]">{row.name}</p>
          <p className="text-sm text-[var(--wkb-ink)] mt-1">{describe(row.spec)}</p>
          <p className="text-xs text-[var(--wkb-ink-muted)] mt-1">
            {new Date(row.created_at).toLocaleDateString()}{row.author && ` by ${row.author}`}{row.author_kind === 'agent' && ' (agent)'}, {row.spec.rules.review_window_days}-day review, terms ID <span className="wkb-mono" title={row.hash}>{row.hash.slice(0, 12)}</span>
          </p>
          {row.notes && <p className="text-sm text-[var(--wkb-ink-muted)] mt-2 whitespace-pre-line">{row.notes}</p>}
          {row.reviewer_note && <p className="text-sm text-[var(--wkb-ink-muted)] mt-2">Review note: {row.reviewer_note}</p>}
        </div>
        <Tag status={row.status} />
      </div>
      <div className="flex flex-wrap items-center gap-2 mt-3">
        <GhostButton onClick={() => onEdit(row)}>Open in structuring</GhostButton>
        {row.status === 'draft' && <>
          <input aria-label="Review note" className={`${INPUT} flex-1 min-w-[10rem]`} placeholder="Review note (optional)" value={note} onChange={e => setNote(e.target.value)} />
          <GhostButton onClick={() => decide('approved')} disabled={busy}>Approve</GhostButton>
          <GhostButton onClick={() => decide('rejected')} disabled={busy}>Reject</GhostButton>
        </>}
      </div>
      {error && <div className="mt-2"><Note tone="error">{error}</Note></div>}
    </li>
  )
}

function Drafts({ onEdit, savedCount }) {
  const [rows, setRows] = useState(null)
  const [error, setError] = useState(null)
  const load = useCallback(() => {
    setError(null)
    listDrafts().then(setRows).catch(e => setError(e.message))
  }, [])
  // Only load by itself if this tab already has the key, so nobody gets a surprise prompt.
  useEffect(() => { if (hasAdminKey()) load() }, [load, savedCount])

  if (error) return <div className="space-y-3"><Note tone="error">Couldn’t load the drafts: {error}</Note><GhostButton onClick={load}>Try again</GhostButton></div>
  if (!rows) return <div className="space-y-3"><Note>Saved deals are private and need the admin key.</Note><GhostButton onClick={load}>Show saved deals</GhostButton></div>
  if (!rows.length) return <Note>No saved deals yet. Build one in Structuring and save it.</Note>
  return <ul className="divide-y divide-[var(--wkb-hairline)]">{rows.map(r => <Draft key={r.hash} row={r} onEdit={onEdit} onDecided={load} />)}</ul>
}

function Sources({ products }) {
  return (
    <ul className="divide-y divide-[var(--wkb-hairline)]">
      {products.map(p => (
        <li key={`${p.product_id}@${p.version}`} className="py-4 first:pt-0">
          <div className="flex items-start justify-between gap-4">
            <p className="text-sm font-medium text-[var(--wkb-ink)]">{p.name} <span className="wkb-mono text-xs font-normal text-[var(--wkb-ink-muted)]">v{p.version}</span></p>
            <Tag status={p.error ? 'not reachable' : 'connected'} />
          </div>
          <p className="text-sm text-[var(--wkb-ink-muted)] mt-1">{p.error ? `${p.error}.` : `${p.sources.length} stations, ${p.locations.length} saved ${p.locations.length === 1 ? 'location' : 'locations'}. ${p.data_source_description}`}</p>
        </li>
      ))}
    </ul>
  )
}

const TABS = [{ id: 'drafts', title: 'Saved deals' }, { id: 'sources', title: 'Data sources' }, { id: 'live', title: 'Live triggers' }]

export default function Management({ products, onEdit, savedCount }) {
  const [tab, setTab] = useState('drafts')
  return (
    <div className="pt-2">
      <SubTabs label="Management" tabs={TABS} active={tab} onChange={setTab} />
      <div className="pt-6">
        {tab === 'drafts' && <Drafts onEdit={onEdit} savedCount={savedCount} />}
        {tab === 'sources' && <Sources products={products} />}
        {tab === 'live' && <TriggerDirectory renderDetail={() => (
          <Link to="/admin" className="text-sm underline text-[var(--wkb-ink-muted)] hover:text-[var(--wkb-ink)]">Open Admin to post a report</Link>
        )} />}
      </div>
    </div>
  )
}
