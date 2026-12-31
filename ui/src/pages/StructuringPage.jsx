import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import PasswordGate from '../components/PasswordGate'
import { Accordion, AccordionSection } from '../components/build-bond/Accordion'
import { GhostButton } from '../components/build-bond/primitives'
import RiskModeling from '../components/structuring/RiskModeling'
import SourcePicker from '../components/structuring/SourcePicker'
import TriggerEditor from '../components/structuring/TriggerEditor'
import ReplayPanel, { ReplaySummary } from '../components/structuring/ReplayPanel'
import SavePanel from '../components/structuring/SavePanel'
import AgentPanel from '../components/structuring/AgentPanel'
import Management from '../components/structuring/Management'
import AdminKeyField from '../components/structuring/AdminKeyField'
import { Note, SubTabs } from '../components/structuring/ui'
import {
  MTA_EXAMPLE, listProducts, loadHistory, newLeg, newSpec, problems as findProblems, replaySpec, startingThreshold,
} from '../lib/structuring'

// Internal structuring dashboard for API-based deals (DEAL 011/PLAN.md §7.1).
// Same scoped design system as /build and /admin (.workshop-page in index.css).

const STORAGE_KEY = 'rhodex_structuring_draft'
const TABS = [
  { id: 'agent', title: 'Agent' }, { id: 'sources', title: 'Sources' }, { id: 'trigger', title: 'Trigger' },
  { id: 'replay', title: 'Replay' }, { id: 'save', title: 'Save' },
]

function savedDraft() {
  try {
    const d = JSON.parse(localStorage.getItem(STORAGE_KEY))
    if (Array.isArray(d?.spec?.legs) && d.spec.product && d.spec.rules) return d
  } catch { /* start fresh */ }
  return { name: '', author: '', notes: '', spec: null }
}

/** Replays the draft shortly after it stops changing. Keeps the last result while the next loads. */
function useReplay(spec) {
  const problems = useMemo(() => findProblems(spec), [spec])
  const [state, setState] = useState({ result: null, error: null, loading: false })
  // Names and review days don't change the history, but resending is cheap and keeps this simple.
  const body = problems.length ? null : JSON.stringify(spec)
  useEffect(() => {
    if (!body) { setState({ result: null, error: null, loading: false }); return }
    const ctl = new AbortController()
    setState(s => ({ ...s, error: null, loading: true }))
    const timer = setTimeout(() => {
      replaySpec(JSON.parse(body), ctl.signal)
        .then(result => setState({ result, error: null, loading: false }))
        .catch(e => { if (!ctl.signal.aborted) setState({ result: null, error: e.message, loading: false }) })
    }, 400)
    return () => { clearTimeout(timer); ctl.abort() }
  }, [body])
  return { ...state, problems }
}

function Structuring({ products, product, draft, setDraft, replay, onSaved }) {
  const [tab, setTab] = useState('sources')
  const [filling, setFilling] = useState([])   // sources whose history is loading to suggest a level
  const { spec } = draft
  const setSpec = useCallback(next => setDraft(d => ({ ...d, spec: typeof next === 'function' ? next(d.spec) : next })), [setDraft])

  function toggle(source) {
    const on = spec.legs.some(l => l.source_id === source.id)
    setSpec(s => ({ ...s, legs: on ? s.legs.filter(l => l.source_id !== source.id) : [...s.legs, newLeg(product, source)] }))
    if (on) return
    const fill = years => setSpec(s => ({
      ...s, legs: s.legs.map(l => (l.source_id === source.id && l.threshold === '' ? { ...l, threshold: startingThreshold(years) } : l)),
    }))
    setFilling(f => [...f, source])
    loadHistory(product, newLeg(product, source)).then(fill).catch(() => { /* the Trigger tab shows the error */ })
      .finally(() => setFilling(f => f.filter(s => s !== source)))
  }

  return (
    <div className="pt-2">
      <SubTabs label="Structuring" tabs={TABS} active={tab} onChange={setTab} />
      <div className="flex flex-wrap items-center justify-between gap-3 py-4 mb-2">
        {tab === 'agent' ? <span /> : <ReplaySummary replay={replay} loadingLabel={spec.legs.find(l => l.threshold === '' && filling.some(f => f.id === l.source_id))?.label} />}
        <div className="flex gap-2">
          <GhostButton onClick={() => setDraft(d => ({ ...d, name: 'MTA storm surge', authorKind: 'person', spec: MTA_EXAMPLE }))}>Load MTA example</GhostButton>
          <GhostButton onClick={() => { setDraft(d => ({ ...d, name: '', notes: '', authorKind: 'person', spec: newSpec(product) })); setTab('sources') }}>Clear</GhostButton>
        </div>
      </div>
      {tab === 'agent' && <AgentPanel onLoad={r => { setDraft(d => ({ ...d, name: r.name, notes: r.notes, author: r.author, authorKind: 'agent', spec: r.spec })); setTab('trigger') }} />}
      {tab === 'sources' && <SourcePicker products={products} product={product} spec={spec} onToggle={toggle} onProduct={p => setSpec(newSpec(p))} />}
      {tab === 'trigger' && <TriggerEditor spec={spec} product={product} onChange={setSpec} />}
      {tab === 'replay' && <ReplayPanel replay={replay} />}
      {tab === 'save' && <SavePanel draft={draft} problems={replay.problems} onMeta={m => setDraft(d => ({ ...d, ...m }))} onSpec={setSpec} onSaved={onSaved} />}
    </div>
  )
}

function Dashboard() {
  const [products, setProducts] = useState(null)
  const [error, setError] = useState(null)
  const [draft, setDraft] = useState(savedDraft)
  const [savedCount, setSavedCount] = useState(0)
  const [opened, setOpened] = useState(0)   // bumping it reopens the Structuring section

  const load = useCallback(() => {
    setError(null)
    listProducts().then(setProducts).catch(e => setError(e.message))
  }, [])
  useEffect(() => { load() }, [load])

  const active = products?.filter(p => p.status === 'active') ?? []
  const product = products?.find(p => p.product_id === draft.spec?.product.id && p.version === draft.spec?.product.version) ?? active[0]
  useEffect(() => {
    if (product && !draft.spec) setDraft(d => ({ ...d, spec: newSpec(product) }))
  }, [product, draft.spec])
  useEffect(() => {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(draft)) } catch { /* private mode: not kept */ }
  }, [draft])

  const replay = useReplay(draft.spec)
  const ready = product && draft.spec

  function edit(row) {
    setDraft(d => ({ ...d, name: row.name, notes: row.notes, spec: row.spec }))
    setOpened(n => n + 1)
  }

  return (
    <main className="max-w-3xl mx-auto px-6 pb-24 pt-6">
      <Accordion key={opened} className="space-y-4" defaultOpen="structuring">
        <AccordionSection id="risk" number="01" title="Risk modeling (soon)"><RiskModeling /></AccordionSection>
        <AccordionSection id="structuring" number="02" title="Structuring">
          {ready ? <Structuring products={active} product={product} draft={draft} setDraft={setDraft} replay={replay} onSaved={() => setSavedCount(n => n + 1)} />
            : <div className="pt-4 space-y-3">{error ? <><Note tone="error">{error}</Note><GhostButton onClick={load}>Try again</GhostButton></> : <Note>Loading data sources…</Note>}</div>}
        </AccordionSection>
        <AccordionSection id="management" number="03" title="Management">
          <Management products={products ?? []} onEdit={edit} savedCount={savedCount} />
        </AccordionSection>
      </Accordion>
    </main>
  )
}

export default function StructuringPage() {
  const [unlocked, setUnlocked] = useState(false)
  return (
    <div className="workshop-page min-h-screen">
      <header className="max-w-3xl mx-auto px-6 pt-8 pb-2">
        <Link to="/admin" className="text-xs wkb-mono text-[var(--wkb-ink-muted)] hover:text-[var(--wkb-ink)]">← Admin</Link>
        <h1 className="text-2xl font-semibold text-[var(--wkb-ink)] mt-2">Structuring</h1>
        <p className="text-sm text-[var(--wkb-ink-muted)] mt-1">Model the risk, set the trigger, check it against history.</p>
        {unlocked && <AdminKeyField />}
      </header>
      {unlocked ? <Dashboard /> : <PasswordGate title="Structuring" onUnlock={() => setUnlocked(true)} />}
    </div>
  )
}
