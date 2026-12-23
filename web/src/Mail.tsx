import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, type Action, type Draft, type Message, type User } from './api'
import { Panel, fmtValue } from './ui'

/** The actions that write to someone outside, so a person checks the text first. */
export const isMailed = (type: string) => type === 'request_evidence' || type === 'notify_party'
const partyWords = (p: string) => fmtValue(p).replace(/_/g, ' ')

// One email dialog for the whole app: `await askEmail(draft)` gives the checked message, or null if it was cancelled.
let openEmail: ((d: Draft) => Promise<Message | null>) | null = null
export const askEmail = (d: Draft) => (openEmail ? openEmail(d) : Promise.resolve(null))

export function EmailDialog() {
  const ref = useRef<HTMLDialogElement>(null)
  const settle = useRef<(m: Message | null) => void>(() => {})
  const [d, setD] = useState<Draft | null>(null)
  useEffect(() => {
    openEmail = (draft) => new Promise((resolve) => { settle.current(null); settle.current = resolve; setD(draft); ref.current?.showModal() })
    return () => { openEmail = null }
  }, [])
  const finish = (m: Message | null) => { settle.current(m); settle.current = () => {}; ref.current?.close() }
  const set = (more: Partial<Draft>) => setD((old) => old && { ...old, ...more })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (d) finish(d.channel === 'other' ? { channel: 'other', note: d.note } : { channel: 'email', to: d.to, subject: d.subject, body: d.body })
  }
  return (
    <dialog ref={ref} className="reason email" aria-labelledby="email-title" onClose={() => finish(null)}>
      {d && <form className="form" onSubmit={submit}>
        <h2 id="email-title">Write to {partyWords(d.party)}</h2>
        {d.mode === 'simulated' && <p className="banner warn">Email is not set up, so this is only recorded. Nothing will be sent.</p>}
        {d.mode === 'test' && <p className="banner warn">Test mode: this goes to {d.test_to}, not to the address below.</p>}
        {d.error && <p className="banner bad">{d.maybe_sent ? 'Careful: ' : 'It was not sent: '}{d.error}.</p>}
        {d.why && <p className="muted small">Our reason, which is not in the email: {d.why}</p>}
        <div className="quick-switch" role="group" aria-label="How to ask">
          <button type="button" className={d.channel === 'email' ? 'on' : ''} aria-pressed={d.channel === 'email'} onClick={() => set({ channel: 'email' })}>Email</button>
          <button type="button" className={d.channel === 'other' ? 'on' : ''} aria-pressed={d.channel === 'other'} onClick={() => set({ channel: 'other' })}>I asked another way</button>
        </div>
        {d.channel === 'other'
          ? <label>How you asked<input required minLength={3} maxLength={500} placeholder="Police portal, reference 123" value={d.note ?? ''} onChange={(e) => set({ note: e.target.value })} /></label>
          : <>
            <label>To<input type="email" required={d.mode !== 'simulated'} value={d.to ?? ''} onChange={(e) => set({ to: e.target.value })} /></label>
            <label>Subject<input required maxLength={200} value={d.subject} onChange={(e) => set({ subject: e.target.value })} /></label>
            <label>Text<textarea required rows={11} maxLength={10000} value={d.body} onChange={(e) => set({ body: e.target.value })} /></label></>}
        <div className="row-btns">
          <button className="primary" type="submit">{d.channel === 'other' ? 'Record it' : d.mode === 'simulated' ? 'Record (not sent)' : d.maybe_sent ? 'Send it again' : 'Send email'}</button>
          <button type="button" className="ghost" onClick={() => finish(null)}>Cancel</button></div>
      </form>}
    </dialog>
  )
}

/** Where an email went, and what it said. */
export function MessageView({ action: a }: { action: Action }) {
  const m = a.message
  const went = a.sent?.channel === 'email' ? `Emailed to ${a.sent.meant_for ? `${a.sent.to} (test, meant for ${a.sent.meant_for})` : a.sent.to}`
    : a.sent?.channel === 'simulated' ? 'Simulated: no email was sent' : null
  if (!m) return went ? <div className="small muted">{went}</div> : null
  if (m.channel === 'other') return <div className="small">Asked another way: {m.note}</div>
  return (
    <details className="small message"><summary>{went ?? `Email to ${m.to || 'an address still to be added'}`}: {m.subject}</summary><pre>{m.body}</pre></details>
  )
}

const PARTIES = ['claimant', 'repairer', 'police', 'policy_admin', 'assessor', 'fire service', 'valuer']

export function Contacts({ caseId, contacts, user, readOnly, run }: { caseId: string; contacts: Record<string, string>; user: User; readOnly: boolean
  run: (fn: () => Promise<unknown>, ok?: string) => Promise<unknown> }) {
  const [party, setParty] = useState('claimant')
  const [email, setEmail] = useState('')
  const canEdit = !readOnly && ['adjuster', 'senior_adjuster', 'siu'].includes(user.role)
  const save = (p: string, e: string | null) => run(() => api(`/cases/${caseId}/contacts`, { body: { party: p, email: e } }), e ? 'Address saved.' : 'Address removed.')
  return (
    <Panel title="Contacts">
      {Object.keys(contacts).length === 0 && <p className="muted small">No addresses yet. An address you write to is kept here.</p>}
      <ul className="contacts">{Object.entries(contacts).map(([p, e]) => (
        <li key={p}><span><b>{partyWords(p)}</b> {e}</span>
          {canEdit && <button className="link" aria-label={`Remove the address of ${partyWords(p)}`} onClick={() => save(p, null)}>Remove</button>}</li>))}</ul>
      {canEdit && <form className="form inline" onSubmit={async (ev) => { ev.preventDefault(); if (await save(party, email)) setEmail('') }}>
        <label>Who<select value={party} onChange={(e) => setParty(e.target.value)}>{PARTIES.map((p) => <option key={p} value={p}>{partyWords(p)}</option>)}</select></label>
        <label>Email address<input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <button type="submit">Save</button>
      </form>}
    </Panel>
  )
}
