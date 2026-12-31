// The browser's one door to the bond store (Supabase, via api/server.py).
//
// Every deploy path (Post deal on /build, Deploy on /admin, anything later)
// follows the same handshake:
//
//   1. createDealRecord  -> draft row, returns its id
//   2. deploy on-chain with that id as dealId
//   3. linkWithRetry     -> attach the deployed address to the row
//
// Step 3 used to be fire-and-forget, so a flaky API left a live bond with no
// row. Now it retries with backoff, and if it still fails the link goes into
// a pending queue (localStorage) that `retryPending` / the Sync button drain.
// Both go through the server's idempotent /bonds/reconcile, so a retry can
// never create a second row. The server reads the bond from the chain before
// writing (ui/api/_onchain.py) and answers 422 if it isn't a RHODEX bond;
// that is final, so it isn't retried or queued.

export const BONDS_API = '/api/bonds'
const PENDING_KEY = 'rhodex_pending_bond_links'

async function post(path, body, { promptForKey = false } = {}) {
  // BOND_CREATE_KEY_REQUIRED (server) locks bond creation to the admin key.
  // Send the key if this tab has one; only createDealRecord asks for it.
  const send = (key) => fetch(`${BONDS_API}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...(key ? { 'X-Admin-Key': key } : {}) },
    body: JSON.stringify(body),
  })
  let res = await send(sessionStorage.getItem(ADMIN_KEY))
  if (res.status === 401 && promptForKey) {
    forgetAdminKey()
    res = await send(adminKey())
  }
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    const err = new Error(data.error || `${path || '/bonds'} failed (${res.status})`)
    // 4xx = the server (or the chain) said no; retrying won't change that.
    // 422 is the on-chain check refusing the bond (api/_onchain.py).
    err.permanent = res.status >= 400 && res.status < 500
    throw err
  }
  return data
}

/** Step 1: draft row. Returns the id to embed on-chain as CatBond.dealId. */
export async function createDealRecord({ cedant, description, maturity, value, trigger = {}, network, environment }) {
  const data = await post('', {
    cedant, description, maturity, value,
    triggerAddress: trigger.address,
    productId: trigger.productId,
    productVersion: trigger.productVersion,
    network, environment,
  }, { promptForKey: true })
  if (!data.dealId) throw new Error(data.error || 'the bond store did not return a bond id')
  return data.dealId
}

/**
 * Does a row exist for this deployed bond? `{ exists, bond }`.
 * Throws if the API itself is unreachable (so callers can tell "no row"
 * from "couldn't check").
 */
export async function checkRecord(network, contractAddress) {
  const q = new URLSearchParams({ network, address: contractAddress })
  const res = await fetch(`${BONDS_API}/status?${q}`)
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.error || `status check failed (${res.status})`)
  return data
}

/**
 * Make sure the deployed bond has one linked row. Idempotent: links the
 * draft if there is one, creates a row if not, no-ops if it's already there.
 * `link` = { network, environment, contractAddress, dealId?, trigger?, cedant?, description?, maturity?, value? }
 */
export async function reconcile(link) {
  const { trigger = {} } = link
  return post('/reconcile', {
    network: link.network, environment: link.environment,
    contractAddress: link.contractAddress, dealId: link.dealId,
    triggerAddress: trigger.address, productId: trigger.productId, productVersion: trigger.productVersion,
    cedant: link.cedant, description: link.description, maturity: link.maturity, value: link.value,
  })
}

// ── Pending queue ────────────────────────────────────────────────────────────

const keyOf = l => `${l.network}|${l.contractAddress}`

export function pendingLinks() {
  try { return JSON.parse(localStorage.getItem(PENDING_KEY) || '[]') } catch { return [] }
}
function savePending(list) {
  try { localStorage.setItem(PENDING_KEY, JSON.stringify(list)) } catch { /* private mode: no queue, manual Sync still works */ }
}
function enqueue(link) {
  savePending([...pendingLinks().filter(l => keyOf(l) !== keyOf(link)), link])
}
function dequeue(link) {
  savePending(pendingLinks().filter(l => keyOf(l) !== keyOf(link)))
}

const sleep = ms => new Promise(r => setTimeout(r, ms))

/**
 * Step 3, with retries. Tries up to `attempts` times (1s, 2s, 4s apart),
 * then parks the link in the pending queue and returns { ok: false, error }.
 * Never throws: the on-chain deploy already succeeded, so the caller shows
 * the outcome instead of failing.
 */
export async function linkWithRetry(link, { attempts = 4, baseDelayMs = 1000 } = {}) {
  let lastError
  for (let i = 0; i < attempts; i++) {
    try {
      const result = await reconcile(link)
      dequeue(link)
      return { ok: true, ...result }
    } catch (e) {
      lastError = e
      if (e.permanent) return { ok: false, permanent: true, error: e.message }   // don't queue a rejection
      if (i < attempts - 1) await sleep(baseDelayMs * 2 ** i)
    }
  }
  enqueue(link)
  return { ok: false, error: lastError?.message || String(lastError) }
}

/** Manual retry of everything parked in the queue. Returns { synced, failed }. */
export async function retryPending() {
  let synced = 0, failed = 0
  for (const link of pendingLinks()) {
    try { await reconcile(link); dequeue(link); synced++ } catch (e) {
      if (e.permanent) dequeue(link)   // the chain refused it; stop retrying
      failed++
    }
  }
  return { synced, failed }
}

// ── Triggers ─────────────────────────────────────────────────────────────────
// A deployed trigger is saved to Supabase (public.triggers) the same way: the
// server reads it from the chain (product snapshot, reporter, latest report)
// and only accepts triggers our company wallet reports to. Idempotent, so
// calling it again refreshes the row; passing scope 'master' marks it as the
// canonical trigger for its deal type on that network. EVM only for now.

export const TRIGGERS_API = '/api/triggers'

// Saving a trigger needs the server's ADMIN_API_KEY. It is typed in once per
// browser tab and never built into the app, which anyone can read.
const ADMIN_KEY = 'rhodex_admin_key'

// Fired whenever the key is set or dropped, so a key field on the page can follow.
export const ADMIN_KEY_EVENT = 'rhodex-admin-key'
const announce = () => window.dispatchEvent(new Event(ADMIN_KEY_EVENT))

export function adminKey() {
  // Some browsers (Cursor's built-in one among them) block prompt() and return null.
  const key = sessionStorage.getItem(ADMIN_KEY) || window.prompt('Admin key:')?.trim()
  if (!key) throw new Error('an admin key is needed for this: enter it in the Admin key field at the top of the page')
  setAdminKey(key)
  return key
}

/** Has this tab already been given a key? / Set one / Drop a key the server refused. */
export const hasAdminKey = () => !!sessionStorage.getItem(ADMIN_KEY)
export function setAdminKey(key) {
  if (sessionStorage.getItem(ADMIN_KEY) === key) return
  sessionStorage.setItem(ADMIN_KEY, key)
  announce()
}
export function forgetAdminKey() {
  sessionStorage.removeItem(ADMIN_KEY)
  announce()
}

/** Save a trigger row. `{ network, address, dealType, scope }` -> the row (with `ready`). */
export async function registerTrigger({ network, address, dealType, scope = 'deal' }) {
  const res = await fetch(TRIGGERS_API, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Admin-Key': adminKey() },
    body: JSON.stringify({ network, address, dealType, scope }),
  })
  const data = await res.json().catch(() => ({}))
  if (res.status === 401) forgetAdminKey()   // ask again next time
  if (!res.ok) throw new Error(data.error || `saving the trigger failed (${res.status})`)
  return data.trigger
}

/** Saved triggers, filtered by any of { network, environment, dealType, scope, status }. */
export async function listTriggers(filters = {}) {
  const q = new URLSearchParams(Object.entries(filters).filter(([, v]) => v))
  const res = await fetch(`${TRIGGERS_API}?${q}`)
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.error || `listing triggers failed (${res.status})`)
  return data
}

/**
 * Re-read a saved trigger from the chain (status, latest report). Call after
 * posting a report. Resolves to the row, or null if the trigger was never
 * saved (nothing to refresh). Other failures throw.
 */
export async function refreshTrigger({ network, address }) {
  const res = await fetch(`${TRIGGERS_API}/refresh`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ network, address }),
  })
  if (res.status === 404) return null
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.error || `refreshing the trigger failed (${res.status})`)
  return data.trigger
}

/** `{ economic: row|null, industry: row|null }` for one network; rows carry `ready` / `not_ready_reason`. */
export async function getCanonicalTriggers(network) {
  const res = await fetch(`${TRIGGERS_API}/canonical?${new URLSearchParams({ network })}`)
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.error || `loading canonical triggers failed (${res.status})`)
  return data
}

/** Re-read a listed bond's lifecycle status (matured, triggered…) from the chain
 *  into its record. Resolves to the row, or null if the bond isn't listed. */
export async function refreshBondStatus({ network, address }) {
  const res = await fetch(`${BONDS_API}/refresh`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ network, address }),
  })
  if (res.status === 404) return null
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.error || `refreshing the bond failed (${res.status})`)
  return data.bond
}

/** Admin's "Refresh from chain": updates every saved trigger and listed bond.
 *  Needs the admin key. Resolves to { triggers, bonds, failed }. */
export async function refreshEverything() {
  const res = await fetch('/api/refresh-all', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Admin-Key': adminKey() },
    body: '{}',
  })
  const data = await res.json().catch(() => ({}))
  if (res.status === 401) forgetAdminKey()
  if (!res.ok) throw new Error(data.error || `refresh failed (${res.status})`)
  return data
}
