// Small pieces shared by the structuring sections, on the workshop (ghost) tokens.

export const INPUT = 'rounded-[8px] border border-[var(--wkb-hairline)] bg-transparent px-3 py-2 text-sm text-[var(--wkb-ink)] placeholder-[var(--wkb-ink-muted)] focus:outline-none focus:border-[var(--wkb-ink-muted)]'

export function SubTabs({ label, tabs, active, onChange }) {
  return (
    <div role="tablist" aria-label={label} className="flex flex-wrap gap-x-6 border-b border-[var(--wkb-hairline)]">
      {tabs.map(t => (
        <button
          key={t.id} type="button" role="tab" aria-selected={active === t.id}
          onClick={() => onChange(t.id)}
          className={[
            '-mb-px border-b py-2.5 text-sm transition-colors',
            active === t.id
              ? 'border-[var(--wkb-ink)] text-[var(--wkb-ink)] font-medium'
              : 'border-transparent text-[var(--wkb-ink-muted)] hover:text-[var(--wkb-ink)]',
          ].join(' ')}
        >
          {t.title}
        </button>
      ))}
    </div>
  )
}

export function Label({ children, htmlFor }) {
  return <label htmlFor={htmlFor} className="block text-xs text-[var(--wkb-ink-muted)] mb-1.5">{children}</label>
}

export function Note({ children, tone = 'muted' }) {
  return <p className={`text-sm ${tone === 'error' ? 'text-red-700' : 'text-[var(--wkb-ink-muted)]'}`}>{children}</p>
}

const STATUS = {
  draft: 'bg-amber-50 text-amber-800 border-amber-200',
  approved: 'bg-green-50 text-green-700 border-green-200',
  rejected: 'bg-gray-100 text-gray-700 border-gray-200',
  connected: 'bg-green-50 text-green-700 border-green-200',
  'not reachable': 'bg-red-50 text-red-700 border-red-200',
  soon: 'bg-transparent text-[var(--wkb-ink-muted)] border-[var(--wkb-hairline)]',
  active: 'bg-green-50 text-green-700 border-green-200',
  in_review: 'bg-amber-50 text-amber-800 border-amber-200',
  triggered: 'bg-blue-50 text-blue-800 border-blue-200',
  matured: 'bg-gray-100 text-gray-700 border-gray-200',
}
export function Tag({ status, label }) {
  return <span className={`shrink-0 rounded-full border px-2 py-0.5 text-xs ${label ? '' : 'capitalize'} ${STATUS[status] ?? STATUS.soon}`}>{label ?? status}</span>
}
