import { useState } from 'react'
import { checkPassword, nicknameGreeting } from '../adminConfig'
import { FilledButton, Panel } from './build-bond/primitives'

// Shared by /admin and /structure. It only hides the page: anything that
// saves or reads private data is protected by the server's admin key.
export default function PasswordGate({ onUnlock, title = 'Admin Access' }) {
  const [name, setName] = useState('')
  const [pw, setPw] = useState('')
  const [error, setError] = useState(false)

  async function handleSubmit(e) {
    e.preventDefault()
    const ok = await checkPassword(pw)
    // "Who are you" is purely cosmetic — never a second factor. A blank or
    // unrecognized name still unlocks fine with no greeting, same as before
    // this field existed.
    if (ok) { onUnlock(nicknameGreeting(name)) } else { setError(true) }
  }

  return (
    <div className="max-w-sm mx-auto mt-24">
      <Panel raised className="p-8">
        <div className="text-center mb-6">
          <div className="text-3xl mb-3">🔒</div>
          <h2 className="text-lg font-semibold text-[var(--wkb-ink)]">{title}</h2>
          <p className="text-sm text-[var(--wkb-ink-muted)] mt-1">Enter your admin password to continue.</p>
        </div>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs text-[var(--wkb-ink-muted)] mb-1">Who are you?</label>
            <input
              type="text"
              value={name}
              onChange={e => setName(e.target.value)}
              placeholder="Optional"
              className="w-full px-4 py-3 rounded-[10px] border border-[var(--wkb-hairline)] bg-transparent text-[var(--wkb-ink)] placeholder-[var(--wkb-ink-muted)] focus:outline-none focus:border-[var(--wkb-ink-muted)]"
            />
          </div>
          <div>
            <label className="block text-xs text-[var(--wkb-ink-muted)] mb-1">Password</label>
            <input
              type="password"
              value={pw}
              onChange={e => { setPw(e.target.value); setError(false) }}
              placeholder="Password"
              className="w-full px-4 py-3 rounded-[10px] border border-[var(--wkb-hairline)] bg-transparent text-[var(--wkb-ink)] placeholder-[var(--wkb-ink-muted)] focus:outline-none focus:border-[var(--wkb-ink-muted)]"
            />
          </div>
          {error && <p className="text-red-600 text-sm">Incorrect password.</p>}
          <FilledButton type="submit" className="w-full">Unlock</FilledButton>
        </form>
        <p className="text-xs text-[var(--wkb-ink-muted)] text-center mt-4 opacity-70">
          Change password in <code className="wkb-mono">src/adminConfig.js</code> before launch.
        </p>
      </Panel>
    </div>
  )
}
