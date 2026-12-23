import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { Epistemic } from './api'

// Every record type has its own icon letter AND label, never colour alone.
const EPI: Record<Epistemic, { label: string; icon: string; cls: string }> = {
  RECORDED_FACT: { label: 'Fact', icon: 'F', cls: 'epi-fact' },
  AI_INFERENCE: { label: 'Inference', icon: 'I', cls: 'epi-inf' },
  USER_INPUT: { label: 'User input', icon: 'U', cls: 'epi-user' },
  AUTOMATED_ACTION: { label: 'Automated', icon: 'A', cls: 'epi-auto' },
  HUMAN_DECISION: { label: 'Human decision', icon: 'H', cls: 'epi-human' },
}

export function EpiBadge({ type }: { type: Epistemic }) {
  const e = EPI[type]
  return <span className={`epi ${e.cls}`} title={type}><b>{e.icon}</b>{e.label}</span>
}

export const EPI_TYPES = Object.keys(EPI) as Epistemic[]
export const epiLabel = (t: Epistemic) => EPI[t].label

export function Pill({ tone, children }: { tone: string; children: ReactNode }) {
  return <span className={`pill pill-${tone}`}>{children}</span>
}

export function Severity({ level }: { level: string }) {
  const tone = level === 'high' ? 'bad' : level === 'medium' ? 'warn' : 'muted'
  return <Pill tone={tone}>{level[0].toUpperCase() + level.slice(1)}</Pill>
}

const STATUS_TONE: Record<string, string> = {
  executed: 'ok', approved: 'info', pending_approval: 'warn', failed: 'bad', rejected: 'muted',
  refused_by_gateway: 'bad', proposed: 'info', active: 'ok', superseded: 'muted', duplicate: 'muted', unreadable: 'bad', partly_read: 'warn',
  open: 'warn', resolved: 'ok', succeeded: 'ok',
}
const STATUS_TEXT: Record<string, string> = {
  pending_approval: 'Needs approval', failed: 'Needs attention', refused_by_gateway: 'Refused by gateway',
  unreadable: 'Could not read', partly_read: 'Partly read',
}

export function Status({ value }: { value: string }) {
  return <Pill tone={STATUS_TONE[value] || 'muted'}>{STATUS_TEXT[value] || value.replace(/_/g, ' ')}</Pill>
}

export function Panel({ title, actions, children, className = '' }:
  { title: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`panel ${className}`}>
      <header className="panel-head"><h2>{title}</h2>{actions && <div className="panel-actions">{actions}</div>}</header>
      <div className="panel-body">{children}</div>
    </section>
  )
}

// One reason dialog for the whole app: `await askReason('Why?')` gives the text, or null if it was cancelled.
let openReason: ((title: string) => Promise<string | null>) | null = null
export const askReason = (title: string) => (openReason ? openReason(title) : Promise.resolve(null))

export function ReasonDialog() {
  const ref = useRef<HTMLDialogElement>(null)
  const settle = useRef<(v: string | null) => void>(() => {})
  const [title, setTitle] = useState('')
  const [text, setText] = useState('')
  useEffect(() => {
    openReason = (t) => new Promise((resolve) => {
      setTitle(t); setText(''); settle.current = resolve; ref.current?.showModal()
    })
    return () => { openReason = null }
  }, [])
  const finish = (v: string | null) => { settle.current(v); settle.current = () => {}; ref.current?.close() }
  return (
    <dialog ref={ref} className="reason" aria-labelledby="reason-title" onClose={() => finish(null)}>
      <form className="form" onSubmit={(e) => { e.preventDefault(); if (text.trim()) finish(text.trim()) }}>
        <h2 id="reason-title">{title}</h2>
        <label>Reason<textarea rows={3} required autoFocus value={text} onChange={(e) => setText(e.target.value)} /></label>
        <p className="muted small">This goes in the audit trail under your name.</p>
        <div className="row-btns"><button className="primary" type="submit" disabled={!text.trim()}>Record reason</button>
          <button type="button" className="ghost" onClick={() => finish(null)}>Cancel</button></div>
      </form>
    </dialog>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="empty">{children}</p>
}

/** Times without a zone are UTC. Browsers would read them as local time, so say it. Plain dates are UTC already. */
export const asUtc = (iso: string) => (/T\d\d:\d\d(:\d\d(\.\d+)?)?$/.test(iso) ? `${iso}Z` : iso)

export function fmtTime(iso?: string | null) {
  if (!iso) return '—'
  const d = new Date(asUtc(iso))
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'UTC' })
}

export function fmtValue(v: unknown): string {
  if (Array.isArray(v)) return v.join(', ')
  if (v && typeof v === 'object') return JSON.stringify(v)
  return v === 'policy_admin' ? 'policy team' : String(v)
}

export const shortId = (id?: string | null) => (id ? id.replace(/^[a-z]+_/, '').slice(0, 6) : '')

export const ACTION_LABEL: Record<string, string> = {
  request_evidence: 'Request evidence', run_analysis: 'Run analysis', order_expert_inspection: 'Order expert inspection',
  escalate_to_siu_review: 'Refer to SIU for review', notify_party: 'Notify party', 'payment.release': 'Release payment',
}
export const actionLabel = (t: string) => ACTION_LABEL[t] || t
