// The server's ADMIN_API_KEY, typed in once per tab. Saving, approving and the
// agent all need it. The page's password gate is checked in the browser only,
// so it can't stand in for this key.
import { useEffect, useState } from 'react'
import { GhostButton } from '../build-bond/primitives'
import { ADMIN_KEY_EVENT, forgetAdminKey, hasAdminKey, setAdminKey } from '../../lib/bondRecord'
import { listDrafts } from '../../lib/structuring'
import { INPUT } from './ui'

export default function AdminKeyField() {
  const [set, setSet] = useState(hasAdminKey)
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => {
    const follow = () => setSet(hasAdminKey())
    window.addEventListener(ADMIN_KEY_EVENT, follow)
    return () => window.removeEventListener(ADMIN_KEY_EVENT, follow)
  }, [])

  async function submit(e) {
    e.preventDefault()
    const key = value.trim()
    if (!key) return
    setBusy(true)
    setError(null)
    setAdminKey(key)
    try {
      await listDrafts()           // a keyed read: a wrong key comes back 401 and is dropped
      setValue('')
    } catch (err) {
      forgetAdminKey()
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  if (set) {
    return (
      <div className="mt-3 flex items-center gap-3 text-xs text-[var(--wkb-ink-muted)]">
        <span>Admin key set for this tab.</span>
        <button type="button" onClick={forgetAdminKey} className="underline hover:text-[var(--wkb-ink)]">Forget it</button>
      </div>
    )
  }
  return (
    <form onSubmit={submit} className="mt-3">
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor="admin-key" className="text-xs text-[var(--wkb-ink-muted)]">Admin key</label>
        <input id="admin-key" type="password" autoComplete="off" value={value}
          onChange={e => setValue(e.target.value)} placeholder="ADMIN_API_KEY from .env"
          className={`${INPUT} w-64 max-w-full`} />
        <GhostButton type="submit" disabled={busy || !value.trim()}>{busy ? 'Checking…' : 'Use key'}</GhostButton>
      </div>
      <p className="mt-1 text-xs text-[var(--wkb-ink-muted)]">Needed to save, approve and run the agent. Kept for this tab only.</p>
      {error && <p className="mt-1 text-xs text-[#b45309]">{error}</p>}
    </form>
  )
}
