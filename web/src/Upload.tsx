import { useRef, useState, type FormEvent } from 'react'
import { api, type Evidence } from './api'

const KINDS = ['photo', 'video', 'video_metadata', 'estimate', 'invoice', 'policy', 'witness_statement', 'expert_report', 'police_report', 'fire_report',
  'valuation', 'item_list', 'policy_wording', 'claim_form', 'photo_damage_tags']

const BY_NAME: [RegExp, string][] = [
  [/\.(mp4|mov|avi|mkv|webm)$/, 'video'], [/dash ?cam.*\.json$/, 'video_metadata'], [/damage ?tags/, 'photo_damage_tags'], [/claim ?form|fnol/, 'claim_form'],
  [/policy ?wording|terms/, 'policy_wording'], [/police|crime/, 'police_report'], [/fire ?(report|service)/, 'fire_report'], [/invoice|receipt/, 'invoice'],
  [/estimate|quote|quotation/, 'estimate'], [/witness|statement/, 'witness_statement'], [/expert|engineer|assessor|inspection/, 'expert_report'],
  [/valuation/, 'valuation'], [/item ?list|inventory/, 'item_list'], [/policy|certificate/, 'policy'], [/\.(jpe?g|png|heic|heif|webp)$/, 'photo']]

/** What a file probably is, from its name alone. Only a suggestion: a person checks it before anything is sent. */
const guess = (name: string) => BY_NAME.find(([p]) => p.test(name.toLowerCase().replace(/[_-]+/g, ' ')))?.[1] ?? ''

type Chosen = { file: File; kind: string; error?: string }
type Run = (fn: () => Promise<unknown>, ok?: string) => Promise<any>

export function Upload({ caseId, active, run }: { caseId: string; active: Evidence[]; run: Run }) {
  const [chosen, setChosen] = useState<Chosen[]>([])
  const [corrects, setCorrects] = useState('')
  const [sending, setSending] = useState(0)  // which file is on its way, or 0
  const picker = useRef<HTMLInputElement>(null)

  function pick(files: FileList | null) {
    if (!files?.length) return
    const picked = [...files].map((file) => ({ file, kind: guess(file.name) }))  // copied now: clearing the picker below empties `files`
    setChosen((c) => [...c, ...picked])
    if (picker.current) picker.current.value = ''  // so the same file can be picked again after it is removed
  }

  async function upload(e: FormEvent) {
    e.preventDefault()
    const failed: Chosen[] = []
    await run(async () => {
      for (const [n, c] of chosen.entries()) {
        setSending(n + 1)
        const form = new FormData()
        form.set('kind', c.kind); form.set('file', c.file)
        if (corrects && chosen.length === 1) form.set('supersedes', corrects)
        try { await api(`/cases/${caseId}/evidence`, { form }) } catch (err: any) { failed.push({ ...c, error: err.message.replace(`${c.file.name} `, 'This file ') }) }
      }
      if (failed.length) {
        await api('/admin/run-worker', { method: 'POST' }).catch(() => {})  // the files that did arrive are still read
        throw new Error(`${chosen.length - failed.length} of ${chosen.length} files added. The rest are listed with the reason.`)
      }
      return true
    }, chosen.length === 1 ? 'Evidence received. Extraction and re-checks queued.' : `${chosen.length} files received. Extraction and re-checks queued.`)
    setChosen(failed); setSending(0)
    if (!failed.length) setCorrects('')
  }

  return (
    <form className="form" onSubmit={upload}>
      <label>Files (you can choose several at once)<input ref={picker} type="file" multiple disabled={!!sending} onChange={(e) => pick(e.target.files)} /></label>
      {chosen.length > 0 && <>
        <p className="muted small">Types are suggested from the file names. Check each one before you upload.</p>
        <ul className="up-list">{chosen.map((c, n) => (
          <li key={n}>
            <span className="up-name">{c.file.name}{c.error && <span className="error">: {c.error}</span>}</span>
            <select aria-label={`Type of ${c.file.name}`} required disabled={!!sending} value={c.kind}
              onChange={(e) => setChosen((all) => all.map((x, i) => i === n ? { ...x, kind: e.target.value } : x))}>
              <option value="" disabled>Choose a type</option>{KINDS.map((k) => <option key={k} value={k}>{k.replace(/_/g, ' ')}</option>)}</select>
            <button type="button" disabled={!!sending} aria-label={`Remove ${c.file.name}`} onClick={() => setChosen((all) => all.filter((_, i) => i !== n))}>Remove</button>
          </li>))}</ul>
        {chosen.length === 1 && <label>Corrects<select disabled={!!sending} value={corrects} onChange={(e) => setCorrects(e.target.value)}><option value="">Nothing (new evidence)</option>
          {active.map((e) => <option key={e.evidence_id} value={e.evidence_id}>{e.filename}</option>)}</select></label>}
        <button className="primary" type="submit" disabled={!!sending}>
          {sending ? `Uploading ${sending} of ${chosen.length}…` : chosen.length === 1 ? 'Upload' : `Upload ${chosen.length} files`}</button></>}
    </form>
  )
}
