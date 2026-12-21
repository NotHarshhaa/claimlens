import type { ReactNode } from 'react'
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
  refused_by_gateway: 'bad', proposed: 'info', active: 'ok', superseded: 'muted', duplicate: 'muted',
  open: 'warn', resolved: 'ok',
}
const STATUS_TEXT: Record<string, string> = {
  pending_approval: 'Needs approval', failed: 'Needs attention', refused_by_gateway: 'Refused by gateway',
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

export function Empty({ children }: { children: ReactNode }) {
  return <p className="empty">{children}</p>
}

export function fmtTime(iso?: string | null) {
  if (!iso) return '—'
  const d = new Date(iso.length === 19 ? iso + 'Z' : iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'UTC' })
}

export function fmtValue(v: unknown): string {
  if (Array.isArray(v)) return v.join(', ')
  if (v && typeof v === 'object') return JSON.stringify(v)
  return String(v)
}

export const shortId = (id?: string | null) => (id ? id.replace(/^[a-z]+_/, '').slice(0, 6) : '')

export const ACTION_LABEL: Record<string, string> = {
  request_evidence: 'Request evidence', run_analysis: 'Run analysis', order_expert_inspection: 'Order expert inspection',
  escalate_to_siu_review: 'Refer to SIU for review', notify_party: 'Notify party', 'payment.release': 'Release payment',
}
export const actionLabel = (t: string) => ACTION_LABEL[t] || t
