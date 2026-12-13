import { useCallback, useEffect, useState } from 'react'
import { listTriggers, refreshEverything } from '../lib/bondRecord'
import { NETWORKS } from '../chains'
import { GhostButton } from './build-bond/primitives'

const STATUS_STYLE = {
  live: 'bg-green-100 text-green-800',
  pending: 'bg-amber-100 text-amber-800',
  stale: 'bg-red-100 text-red-800',
  retired: 'bg-gray-200 text-gray-700',
}

function networkLabel(id) {
  return NETWORKS.find(n => id === n.id || id.startsWith(`${n.id}:`))?.label ?? id
}

/** The data source a trigger reports on. Today that's a product + one value
 *  path; when triggers move to a dynamic schema (NOAA plan), change it here. */
function apiLabel(row) {
  return { name: `${row.product_id} v${row.product_version}`, detail: row.value_path }
}

/**
 * Searchable list of saved triggers (GET /api/triggers).
 * `renderDetail(row)` draws what's shown under an opened row.
 */
export default function TriggerDirectory({ renderDetail }) {
  const [rows, setRows] = useState(null)
  const [error, setError] = useState(null)
  const [query, setQuery] = useState('')
  const [openId, setOpenId] = useState(null)
  const [syncing, setSyncing] = useState(false)
  const [syncNote, setSyncNote] = useState('')

  // No scheduler yet: this is how the database catches up with the chain.
  async function syncFromChain() {
    setSyncing(true); setSyncNote('')
    try {
      const r = await refreshEverything()
      setSyncNote(
        `Checked ${r.triggers.checked} triggers (${r.triggers.changed} changed) and ${r.bonds.checked} bonds (${r.bonds.changed} changed)` +
        (r.failed.length ? `; ${r.failed.length} couldn't be read.` : '.'))
      load()
    } catch (e) {
      setSyncNote(`Refresh failed: ${e.message}`)
    } finally {
      setSyncing(false)
    }
  }

  const load = useCallback(() => {
    setError(null)
    listTriggers().then(setRows).catch(e => setError(e.message))
  }, [])
  useEffect(() => { load() }, [load])

  const words = query.toLowerCase().split(/\s+/).filter(Boolean)
  const shown = (rows ?? []).filter(row => {
    const text = [
      row.address, row.network, networkLabel(row.network), row.status, row.deal_type,
      row.scope === 'master' ? 'canonical' : 'one-off', row.product_id, row.value_path,
    ].join(' ').toLowerCase()
    return words.every(w => text.includes(w))
  })

  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        <input
          type="search" value={query} onChange={e => setQuery(e.target.value)}
          placeholder="Search by address, network, status, API…"
          aria-label="Search triggers"
          className="flex-1 min-w-0 border border-[var(--wkb-hairline)] bg-transparent px-3 py-1.5 text-sm text-[var(--wkb-ink)] placeholder-[var(--wkb-ink-muted)] focus:outline-none focus:border-[var(--wkb-ink-muted)]"
        />
        <GhostButton className="flex-shrink-0" onClick={load}>Reload</GhostButton>
        <GhostButton className="flex-shrink-0" highlight onClick={syncFromChain} disabled={syncing}>
          {syncing ? 'Refreshing…' : 'Refresh from chain'}
        </GhostButton>
      </div>
      {syncNote && <p className="text-xs text-[var(--wkb-ink-muted)]">{syncNote}</p>}

      {error && <p className="text-xs text-red-600">Couldn't load triggers: {error}</p>}
      {!rows && !error && <p className="text-xs text-[var(--wkb-ink-muted)]">Loading triggers…</p>}
      {rows && shown.length === 0 && (
        <p className="text-xs text-[var(--wkb-ink-muted)]">
          {rows.length === 0 ? 'No triggers saved yet. Deploy one in the Deploy section.' : 'No triggers match that search.'}
        </p>
      )}

      {shown.map(row => {
        const api = apiLabel(row)
        const open = openId === row.id
        return (
          <div key={row.id} className="border border-[var(--wkb-hairline)]" style={{ background: 'var(--wkb-panel)' }}>
            <button
              onClick={() => setOpenId(open ? null : row.id)}
              aria-expanded={open}
              className="w-full text-left p-4"
            >
              <div className="flex items-center justify-between gap-3">
                <div className="text-sm font-medium text-[var(--wkb-ink)] capitalize">
                  {row.deal_type ?? 'Trigger'}{row.scope === 'master' ? ' · canonical' : ''}
                </div>
                <span className={`px-2 py-0.5 text-xs font-semibold uppercase ${STATUS_STYLE[row.status] ?? ''}`}>
                  {row.status}
                </span>
              </div>
              <div className="text-xs text-[var(--wkb-ink-muted)] wkb-mono break-all mt-0.5">{row.address}</div>
              <dl className="grid grid-cols-3 gap-3 mt-3 text-xs">
                <div>
                  <dt className="text-[var(--wkb-ink-muted)] uppercase tracking-wide">Network</dt>
                  <dd className="text-[var(--wkb-ink)] mt-0.5">{networkLabel(row.network)}</dd>
                </div>
                <div className="min-w-0">
                  <dt className="text-[var(--wkb-ink-muted)] uppercase tracking-wide">API</dt>
                  <dd className="text-[var(--wkb-ink)] mt-0.5 wkb-mono">{api.name}</dd>
                  <dd className="text-[var(--wkb-ink-muted)] truncate" title={api.detail}>{api.detail}</dd>
                </div>
                <div>
                  <dt className="text-[var(--wkb-ink-muted)] uppercase tracking-wide">Cat bonds</dt>
                  <dd className="text-[var(--wkb-ink)] mt-0.5 wkb-tabular">{row.bond_count}</dd>
                </div>
              </dl>
            </button>
            {open && <div className="px-4 pb-4">{renderDetail(row)}</div>}
          </div>
        )
      })}
    </div>
  )
}
