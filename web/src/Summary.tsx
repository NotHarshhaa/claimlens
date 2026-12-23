import { useCallback, useEffect, useState } from 'react'
import { ApiError, api, download, type SummarySection, type SummaryView, type User } from './api'
import { EpiBadge, Panel, fmtTime } from './ui'

// Text not signed yet, kept while the person looks at other tabs of the case.
type Work = { overview?: string; assessment: string; leftOut: string[] }
const unsigned = new Map<string, Work>()
const NONE: Work = { assessment: '', leftOut: [] }

function Lines({ sections, leftOut, onToggle }: { sections: SummarySection[]; leftOut?: string[]; onToggle?: (key: string) => void }) {
  return sections.map((s) => (
    <section key={s.title} className="sum-section">
      <h3>{s.title}</h3>
      <ul>{s.lines.map((x) => {
        const out = leftOut?.includes(x.key)
        const text = <span className={out ? 'sum-out' : ''}>{x.text}{x.warn && <b className="bad-text"> ({x.warn})</b>}{' '}
          <span className="sum-src"><EpiBadge type={x.type} />{x.sources.map((f) => <span key={f.evidence_id} className="chip">{f.filename}</span>)}</span></span>
        return <li key={x.key}>{onToggle ? <label><input type="checkbox" checked={!out} onChange={() => onToggle(x.key)} />{text}</label> : text}</li>
      })}</ul>
    </section>))
}

/** The summary drafted from the record. A person checks it, adds their view and signs. */
export function SummaryTab({ caseId, seq, asOf, readOnly, user, onSigned }:
  { caseId: string; seq: number; asOf?: string; readOnly: boolean; user: User; onSigned: () => Promise<void> }) {
  const [v, setV] = useState<SummaryView | null>(null)
  const [msg, setMsg] = useState('')
  const mine = `${caseId}:${user.id}`  // one person's unsigned view is never offered to another
  const [work, setWork] = useState<Work>(() => unsigned.get(mine) ?? NONE)
  const change = (more: Partial<Work>) => setWork((w) => { const next = { ...w, ...more }; unsigned.set(mine, next); return next })
  const load = useCallback(async () => {
    try { setV(await api<SummaryView>(`/cases/${caseId}/summary${asOf ? `?as_of=${encodeURIComponent(asOf)}` : ''}`)) } catch (e: any) { setMsg(e.message) }
  }, [caseId, asOf])
  useEffect(() => { load() }, [load, seq])  // the case view moves `seq` on whenever anything is added to the claim

  if (!v) return <Panel title="Case summary"><p className="muted">{msg || 'Drafting…'}</p></Panel>
  const signed = v.signed
  const overview = work.overview ?? v.opening
  const keys = v.sections.flatMap((s) => s.lines.map((x) => x.key))
  const leftOut = work.leftOut.filter((k) => keys.includes(k))
  const canSign = overview.trim() && work.assessment.trim().length >= 10

  async function sign() {
    setMsg('')
    try {
      await api(`/cases/${caseId}/summary`, { body: { signature: v!.signature, overview, assessment: work.assessment, left_out: leftOut } })
      unsigned.delete(mine); setWork(NONE); setMsg('Signed. It is in the audit trail under your name.')
      await onSigned()
    } catch (e: any) {
      setMsg(e.message)
      if (e instanceof ApiError && e.status === 409) await load()
    }
  }
  const save = () => download(`/cases/${caseId}/summary.pdf`).catch((e) => setMsg(e.message))
  const pdf = asOf ? null : <button onClick={save}>{signed ? 'Download PDF' : 'Download draft PDF'}</button>

  return (
    <div className="stack">
      {msg && <p className="notice" role="status">{msg}</p>}
      {signed && (
        <Panel title="Signed summary" actions={pdf}>
          <p className="muted small">Signed by {signed.signed_by} on {fmtTime(signed.recorded_at)}{v.times_signed > 1 && `, version ${v.times_signed}`}</p>
          {signed.out_of_date && (
            <details className="banner warn sum-changed" open>
              <summary><b>The claim has changed since this was signed.</b> Check the draft below and sign again.</summary>
              <ul>{signed.added.map((t) => <li key={`a${t}`}>New: {t}</li>)}{signed.removed.map((t) => <li key={`r${t}`}>No longer applies: {t}</li>)}</ul>
            </details>)}
          <h3>Overview</h3><p className="sum-text">{signed.overview}</p>
          <h3>View of {signed.signed_by}</h3><p className="sum-text">{signed.assessment}</p>
          <details><summary>What it was based on</summary><Lines sections={signed.sections} /></details>
          {signed.left_out.length > 0 && <details><summary>{signed.left_out.length} left out by {signed.signed_by}</summary><ul>{signed.left_out.map((x) => <li key={x.key}>{x.text}</li>)}</ul></details>}
        </Panel>)}
      <Panel title={signed ? 'Draft of a new version' : 'Drafted summary'} actions={!signed && pdf}>
        <p className="muted small">Built line by line from the case record. No AI wrote any of it. {!readOnly && 'Untick what a reader does not need: it is kept and listed as left out.'}</p>
        {readOnly ? <p className="sum-text">{v.opening}</p>
          : <label className="sum-field">Overview<textarea rows={4} maxLength={10000} value={overview} onChange={(e) => change({ overview: e.target.value })} /></label>}
        <Lines sections={v.sections} leftOut={leftOut} onToggle={readOnly ? undefined : (k) => change({ leftOut: leftOut.includes(k) ? leftOut.filter((x) => x !== k) : [...leftOut, k] })} />
        {!readOnly && <>
          <label className="sum-field">Your view of the claim<textarea rows={4} maxLength={10000} placeholder="What you make of it, what you recommend, and why" value={work.assessment}
            onChange={(e) => change({ assessment: e.target.value })} /></label>
          <div className="row-btns"><button className="primary" disabled={!canSign} onClick={sign}>Sign as {user.name.split(' (')[0]}</button>
            <span className="muted small">{canSign ? 'A summary is not a decision. Record those in the Decisions tab.' : 'Write your view to sign.'}</span></div></>}
      </Panel>
    </div>
  )
}
