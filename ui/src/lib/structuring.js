// The browser's door to the structuring API (ui/api/index.py, /api/structuring).
//
// A draft IS a trigger spec: the same JSON the server validates, hashes and
// replays, and the same JSON an agent would write. The page edits it directly,
// so there is no second format to keep in step.

import { adminKey, forgetAdminKey } from './bondRecord'

const API = '/api/structuring'

export const MAX_LEGS = 3
export const DEFAULT_EVENT_HOURS = 72
export const DEFAULT_REVIEW_DAYS = 45

async function call(path, { body, keyed = false, signal } = {}) {
  const res = await fetch(`${API}${path}`, {
    method: body ? 'POST' : 'GET',
    headers: {
      ...(body ? { 'Content-Type': 'application/json' } : {}),
      ...(keyed ? { 'X-Admin-Key': adminKey() } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    signal,
  })
  const data = await res.json().catch(() => null)
  if (keyed && res.status === 401) forgetAdminKey()   // ask again next time
  if (!res.ok || data === null) {
    const err = new Error(data?.error || `The structuring API didn't answer (${res.status}). Is ui/api running?`)
    err.errors = data?.errors
    throw err
  }
  return data
}

export const listProducts = () => call('/products')
export const validateText = text => call('/validate', { body: { text } })
export const replaySpec = (spec, signal) => call('/replay', { body: { spec }, signal })
export const draftWithAgent = brief => call('/agent', { body: { brief }, keyed: true })
export const listLiveDeals = (fresh = false) => call(`/live${fresh ? '?fresh=1' : ''}`)
export const listDrafts = () => call('/specs', { keyed: true })
export const saveDraft = draft => call('/specs', { body: draft, keyed: true })
export const decideDraft = (hash, decision) => call(`/specs/${hash}/decision`, { body: decision, keyed: true })

// Yearly peaks per source. Kept for the life of the page; a failure isn't kept.
const histories = new Map()
export function loadHistory(product, leg) {
  const q = new URLSearchParams({
    product: product.product_id, version: product.version, source: leg.source_id, metric: leg.metric,
  }).toString()
  if (!histories.has(q)) {
    const p = call(`/history?${q}`).then(d => d.years)
    p.catch(() => histories.delete(q))
    histories.set(q, p)
  }
  return histories.get(q)
}

// ── Building a spec ──────────────────────────────────────────────────────────

export function newSpec(product) {
  return {
    spec_version: 1,
    product: { id: product.product_id, version: product.version },
    combine: 'all',
    event_window_hours: DEFAULT_EVENT_HOURS,
    legs: [],
    rules: { source_offline: 'keep_peak_so_far', review_window_days: DEFAULT_REVIEW_DAYS },
  }
}

/** A leg on `source`. Its threshold is filled in once its history has loaded. */
export function newLeg(product, source) {
  const [metric, m] = Object.entries(product.metrics)[0]
  return {
    source_id: source.id, label: source.name, metric,
    aggregate: 'max', op: '>=', threshold: '', units: m.units, resolution: m.resolutions[0],
  }
}

/** Starting level for a new leg: the record high, rounded down to 0.1. */
export function startingThreshold(years) {
  if (!years.length) return ''
  return Math.max(0.1, Math.floor(Math.max(...years.map(y => y.value)) * 10 + 1e-9) / 10).toFixed(1)
}

const wholeBetween = (v, lo, hi) => Number.isInteger(v) && v >= lo && v <= hi

/** What still needs fixing, in plain words. The server has the final say. */
export function problems(spec) {
  const out = []
  if (!spec?.legs?.length) out.push('Pick at least one source.')
  for (const leg of spec?.legs ?? []) {
    if (!/^(0|[1-9]\d{0,11})(\.\d{1,6})?$/.test(leg.threshold) || Number(leg.threshold) <= 0) {
      out.push(`Set a level for ${leg.label}.`)
    }
  }
  if (spec && !wholeBetween(spec.event_window_hours, 1, 720)) out.push('The event window must be 1 to 720 hours.')
  if (spec && !wholeBetween(spec.rules.review_window_days, 1, 365)) out.push('The review window must be 1 to 365 days.')
  return out
}

/** Same terms as DEAL 011/specs/mta-demo.v1.json (so the same hash). */
export const MTA_EXAMPLE = {
  spec_version: 1,
  product: { id: 'noaa_water_level', version: 1 },
  combine: 'all',
  event_window_hours: 72,
  legs: [
    { source_id: '8518750', label: 'The Battery', metric: 'water_level', aggregate: 'max', op: '>=', threshold: '8.0', units: 'ft_mllw', resolution: '6min' },
    { source_id: '8531680', label: 'Sandy Hook', metric: 'water_level', aggregate: 'max', op: '>=', threshold: '12.0', units: 'ft_mllw', resolution: '6min' },
  ],
  rules: { source_offline: 'keep_peak_so_far', review_window_days: 45 },
}
