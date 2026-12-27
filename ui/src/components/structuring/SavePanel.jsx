import { useId, useState } from 'react'
import { saveDraft, validateText } from '../../lib/structuring'
import { FilledButton, GhostButton } from '../build-bond/primitives'
import { INPUT, Label, Note } from './ui'

export default function SavePanel({ draft, problems, onMeta, onSpec, onSaved }) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState(null)   // { ok, text }
  const [pasting, setPasting] = useState(false)
  const [text, setText] = useState('')
  const [pasteErrors, setPasteErrors] = useState([])
  const id = useId()
  const json = JSON.stringify(draft.spec, null, 2)

  async function save() {
    setBusy(true); setMessage(null)
    try {
      const row = await saveDraft({ spec: draft.spec, name: draft.name, notes: draft.notes, author: draft.author, authorKind: draft.authorKind ?? 'person' })
      setMessage({ ok: true, text: `Saved. Terms ID ${row.hash.slice(0, 12)}. Review it in Management.` })
      onSaved()
    } catch (e) { setMessage({ ok: false, text: e.message }) }
    setBusy(false)
  }
  async function apply() {
    setPasteErrors([])
    try {
      const { spec } = await validateText(text)
      onSpec(spec); setPasting(false); setText(''); setMessage({ ok: true, text: 'Loaded the pasted deal.' })
    } catch (e) { setPasteErrors(e.errors ?? [e.message]) }
  }
  async function copy() {
    try { await navigator.clipboard.writeText(json); setMessage({ ok: true, text: 'Copied the deal as JSON.' }) }
    catch { setMessage({ ok: false, text: 'Your browser blocked copying. Select the text below instead.' }) }
  }

  return (
    <div className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-2">
        <div><Label htmlFor={`${id}-n`}>Deal name</Label>
          <input id={`${id}-n`} className={`${INPUT} w-full`} value={draft.name} onChange={e => onMeta({ name: e.target.value })} placeholder="MTA storm surge" /></div>
        <div><Label htmlFor={`${id}-a`}>Your name</Label>
          <input id={`${id}-a`} className={`${INPUT} w-full`} value={draft.author} onChange={e => onMeta({ author: e.target.value })} /></div>
      </div>
      <div><Label htmlFor={`${id}-t`}>Why these sources and levels</Label>
        <textarea id={`${id}-t`} rows={3} className={`${INPUT} w-full`} value={draft.notes} onChange={e => onMeta({ notes: e.target.value })} /></div>

      <div className="flex flex-wrap items-center gap-3">
        <FilledButton onClick={save} disabled={busy || problems.length > 0 || !draft.name.trim()}>{busy ? 'Saving…' : 'Save draft'}</FilledButton>
        <GhostButton onClick={copy} disabled={problems.length > 0}>Copy JSON</GhostButton>
        <GhostButton onClick={() => setPasting(p => !p)} aria-expanded={pasting}>Paste JSON</GhostButton>
      </div>
      {problems.length > 0 ? <Note>{problems.join(' ')}</Note> : !draft.name.trim() && <Note>Name the deal to save it.</Note>}
      {message && <Note tone={message.ok ? 'muted' : 'error'}>{message.text}</Note>}

      {pasting && (
        <div>
          <Label htmlFor={`${id}-j`}>Paste a deal from a colleague or an agent. It replaces the one you’re editing.</Label>
          <textarea id={`${id}-j`} rows={8} spellCheck={false} className={`${INPUT} w-full wkb-mono text-xs`} value={text} onChange={e => setText(e.target.value)} />
          {pasteErrors.length > 0 && <ul className="mt-2 list-disc pl-5 text-sm text-red-700">{pasteErrors.map(e => <li key={e}>{e}</li>)}</ul>}
          <GhostButton className="mt-3" onClick={apply} disabled={!text.trim()}>Check and load</GhostButton>
        </div>
      )}

      <details>
        <summary className="cursor-pointer text-sm text-[var(--wkb-ink-muted)]">Show the deal as JSON</summary>
        <pre className="wkb-mono text-xs mt-2 p-4 overflow-x-auto rounded-[10px] border border-[var(--wkb-hairline)]">{json}</pre>
      </details>
    </div>
  )
}
