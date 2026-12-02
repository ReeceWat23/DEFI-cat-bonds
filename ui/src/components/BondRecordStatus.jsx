import { useCallback, useEffect, useState } from 'react'
import { checkRecord, reconcile, pendingLinks, retryPending } from '../lib/bondRecord'
import { GhostButton } from './build-bond/primitives'

// "Did this bond land in Supabase?" for any deployed bond, with a manual
// Sync that is safe to press repeatedly (the server's reconcile is idempotent).
// `link` is the same object lib/bondRecord.js takes; omit fields you don't
// know. Used after Admin deploys; drop it on any page that shows a bond.
export default function BondRecordStatus({ link, refreshKey }) {
  const { network, contractAddress } = link
  const [state, setState] = useState({ phase: 'checking' })   // checking | ok | missing | unreachable

  const check = useCallback(async () => {
    setState({ phase: 'checking' })
    try {
      const { exists, bond } = await checkRecord(network, contractAddress)
      setState(exists ? { phase: 'ok', id: bond.id } : { phase: 'missing' })
    } catch (e) {
      setState({ phase: 'unreachable', error: e.message })
    }
  }, [network, contractAddress])

  useEffect(() => { check() }, [check, refreshKey])

  async function sync() {
    setState({ phase: 'checking' })
    try {
      const out = await reconcile(link)
      await retryPending()   // drain anything else that was parked
      setState({ phase: 'ok', id: out.bond.id })
    } catch (e) {
      setState({ phase: 'unreachable', error: e.message })
    }
  }

  const queued = pendingLinks().length
  return (
    <div className="text-xs mt-2 flex items-center gap-2 flex-wrap">
      {state.phase === 'checking' && <span className="text-[var(--wkb-ink-muted)]">Checking bond record…</span>}
      {state.phase === 'ok' && <span className="text-green-700">✓ In Supabase (bond #{state.id})</span>}
      {state.phase === 'missing' && <span className="text-red-600">✗ Not in Supabase: the deploy succeeded but the record never linked.</span>}
      {state.phase === 'unreachable' && <span className="text-red-600">✗ Couldn't reach the bond API: {state.error}</span>}
      {state.phase !== 'ok' && state.phase !== 'checking' && <GhostButton onClick={sync}>Sync to Supabase</GhostButton>}
      {state.phase === 'ok' && <GhostButton onClick={check}>Re-check</GhostButton>}
      {queued > 0 && <span className="text-[var(--wkb-ink-muted)]">{queued} link{queued > 1 ? 's' : ''} queued for retry</span>}
    </div>
  )
}
