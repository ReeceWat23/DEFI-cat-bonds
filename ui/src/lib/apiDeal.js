// API-based (DEAL 011) bonds: how to recognise one and read its terms.
//
// An API deal's trigger reports a ratio scaled by 1e9 (units "ratio_1e9") and
// stores the SHA-256 of the deal's spec as its valuePath; every bond on it
// pays at 1e9. The page fetches the spec and each report's evidence file by
// those on-chain hashes; the API checks the files against them before
// serving (ui/api/_evidence.py). See DEAL 011/PLAN.md §4.

import { useEffect, useState } from 'react'

export const API_UNITS = 'ratio_1e9'
export const SCALE = 1e9

export const isApiTrigger = (trigger) => trigger?.units === API_UNITS

/** On-chain ratio (bigint or number) as a plain number, 1.0 = pays. */
export const toScore = (v) => (v === undefined || v === null ? undefined : Number(v) / SCALE)

export const formatScore = (v) => {
  const s = toScore(v)
  return s === undefined ? '—' : s.toFixed(3)
}

const HASH = /^(0x)?[0-9a-fA-F]{64}$/
const ZERO_REF = /^(0x)?0{64}$/

function useJson(url) {
  const [state, setState] = useState({ data: undefined, error: null })
  useEffect(() => {
    setState({ data: undefined, error: null })
    if (!url) return
    let cancelled = false
    fetch(url)
      .then(async res => {
        const body = await res.json().catch(() => ({}))
        if (!res.ok) throw new Error(body.error || `HTTP ${res.status}`)
        return body
      })
      .then(data => { if (!cancelled) setState({ data, error: null }) })
      .catch(error => { if (!cancelled) setState({ data: undefined, error }) })
    return () => { cancelled = true }
  }, [url])
  return state
}

/**
 * The deal's terms (from the spec hash on its trigger) and the latest report's
 * evidence (from its monitorRef). Either is undefined while loading or if this
 * server doesn't have the file; `dealError` / `evidenceError` say why.
 */
export function useApiDeal(specHash, monitorRef) {
  const dealUrl = specHash && HASH.test(specHash) ? `/api/structuring/deal/${specHash.replace(/^0x/, '')}` : null
  const evidenceUrl = monitorRef && HASH.test(monitorRef) && !ZERO_REF.test(monitorRef)
    ? `/api/structuring/evidence/${monitorRef.replace(/^0x/, '')}` : null
  const deal = useJson(dealUrl)
  const evidence = useJson(evidenceUrl)
  return {
    deal: deal.data, dealError: deal.error,
    evidence: evidence.data, evidenceError: evidence.error, evidenceUrl,
  }
}

/** "The Battery ≥ 8.0 ft and Sandy Hook ≥ 12.0 ft, within 72 hours" */
export function conditionText(deal) {
  if (!deal) return ''
  const legs = deal.legs.map(l => `${l.label} ≥ ${l.threshold} ${l.units_label}`)
  const joined = legs.length < 2 ? legs.join('') : `${legs.slice(0, -1).join(', ')} ${deal.spec.combine === 'all' ? 'and' : 'or'} ${legs.at(-1)}`
  const window = deal.spec.combine === 'all' && legs.length > 1 ? `, within ${deal.spec.event_window_hours} hours` : ''
  return joined + window
}

/** Days, hours or minutes left until a unix-seconds deadline, e.g. "12 days". */
export function timeLeft(deadline, now = Math.floor(Date.now() / 1000)) {
  const s = Number(deadline) - now
  if (s <= 0) return 'none'
  if (s >= 86400) return `${Math.floor(s / 86400)} day${s >= 2 * 86400 ? 's' : ''}`
  if (s >= 3600) return `${Math.floor(s / 3600)} h`
  return `${Math.max(1, Math.floor(s / 60))} min`
}
