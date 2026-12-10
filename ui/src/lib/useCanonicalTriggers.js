import { useEffect, useState } from 'react'
import { getCanonicalTriggers } from './bondRecord'

/**
 * The saved canonical triggers for one network (Supabase public.triggers via
 * GET /api/triggers/canonical). Pass null to skip, e.g. on local chains and
 * Solana, which still read the hardcoded registry.
 *
 * Returns { rows, loading, error }: rows is { economic: row|null, industry: row|null },
 * each row carrying `ready` and `not_ready_reason`.
 */
export function useCanonicalTriggers(network) {
  const [state, setState] = useState({ rows: null, loading: !!network, error: null })
  useEffect(() => {
    if (!network) { setState({ rows: null, loading: false, error: null }); return }
    let live = true
    setState({ rows: null, loading: true, error: null })
    getCanonicalTriggers(network)
      .then(rows => { if (live) setState({ rows, loading: false, error: null }) })
      .catch(e => { if (live) setState({ rows: null, loading: false, error: e.message }) })
    return () => { live = false }
  }, [network])
  return state
}
