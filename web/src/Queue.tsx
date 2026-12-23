import { useCallback, useEffect, useRef, useState } from 'react'
import { api, type Draft, type QueueItem, type QueueView, type User } from './api'
import { askEmail } from './Mail'
import { Empty, Panel, Pill, fmtTime } from './ui'

type Scope = QueueView['scope']
const SCOPES: [Scope, string][] = [['mine', 'My work'], ['unassigned', 'Unassigned'], ['all', 'Everyone']]
const EMPTY: Record<Scope, string> = {
  mine: 'Nothing needs you right now. Take a claim from Unassigned.', unassigned: 'Every open claim has someone working on it.', all: 'No claims yet. Load a sample below to start.' }
type Group = 'first' | QueueItem['status']
const GROUPS: [Group, string][] = [['first', 'Most urgent'], ['todo', 'To do'], ['waiting', 'Waiting for others'], ['done', 'Decided']]
const groupOf = (i: QueueItem): Group => (i.urgency === 'now' && i.status !== 'done' ? 'first' : i.status)
const PAGE = 50
const canWork = (u: User) => ['adjuster', 'senior_adjuster', 'siu'].includes(u.role)

/** What needs a person first, why, and by when. */
export function Queue({ user }: { user: User }) {
  const [scope, setScope] = useState<Scope | null>(null)  // null until we know which list has something in it
  const [find, setFind] = useState('')
  const [offset, setOffset] = useState(0)
  const [q, setQ] = useState<QueueView | null>(null)
  const [msg, setMsg] = useState('')

  const load = useCallback(async () => {
    const get = (s: Scope) => api<QueueView>(`/queue?scope=${s}&limit=${PAGE}&offset=${offset}&find=${encodeURIComponent(find)}`)
    let r = await get(scope ?? 'mine')
    if (!scope && !r.total) r = await get(canWork(user) && r.scopes.unassigned ? 'unassigned' : 'all')
    return r
  }, [scope, find, offset, user])

  // Only the newest request for the list now on screen may fill it. Slower, older answers are dropped.
  const newest = useRef(0)
  const current = useRef(load)
  const refresh = useCallback(async (failed: (why: string) => void = setMsg) => {
    const n = ++newest.current
    try {
      const r = await current.current()
      if (n === newest.current) setQ(r)
    } catch (e: any) { if (n === newest.current) failed(e.message) }
  }, [])

  useEffect(() => {
    current.current = load
    const first = setTimeout(() => refresh(), find ? 250 : 0)  // wait for a pause in typing
    const id = setInterval(() => refresh(), 10000)
    return () => { newest.current++; clearTimeout(first); clearInterval(id) }
  }, [load, find, refresh])

  async function act(path: string, body: unknown, ok: string) {
    let said = ok
    try {
      await api(path, { method: 'POST', body })
      await api('/admin/run-worker', { method: 'POST' }).catch(() => {})
    } catch (e: any) { said = e.message }
    setMsg(said)
    await refresh(() => setMsg(`${said} The list could not be refreshed, so it may be out of date. It will try again shortly.`))
  }

  async function remind(i: QueueItem, id: string) {
    let message
    try { message = await askEmail(await api<Draft>(`/actions/${id}/draft`)) } catch (e: any) { setMsg(e.message); return }
    if (message) await act(`/actions/${id}/remind`, { message }, `Reminder queued for ${i.claim_number}. If it cannot be delivered, this list will say so.`)
  }

  if (!q) return <Panel title="Work queue"><p className="muted">{msg || 'Loading…'}</p></Panel>
  return (
    <Panel title="Work queue" actions={
      <input type="search" aria-label="Find a claim number" placeholder="Find a claim number" value={find} onChange={(e) => { setFind(e.target.value); setOffset(0) }} />}>
      <div className="quick-switch q-scopes" role="group" aria-label="Whose work">
        {SCOPES.map(([s, label]) => (
          <button key={s} className={q.scope === s ? 'on' : ''} aria-pressed={q.scope === s} onClick={() => { setScope(s); setOffset(0); setMsg('') }}>{label} ({q.scopes[s]})</button>))}
      </div>
      <p className="muted small">{q.counts.todo} to do, {q.counts.waiting} waiting for others{q.overdue > 0 && <>, <b className="bad-text">{q.overdue} overdue</b></>}</p>
      {msg && <p className="notice" role="status">{msg}</p>}
      {q.total === 0 && <Empty>{find ? `No claim number contains “${find}” here.` : EMPTY[q.scope]}</Empty>}
      {GROUPS.map(([group, title]) => {
        const items = q.items.filter((i) => groupOf(i) === group)
        return items.length > 0 && (
          <section key={group} aria-label={title}>
            <h3 className="q-head">{title}</h3>
            <ul className="q-list">{items.map((i) => <Row key={i.case_id} item={i} user={user} act={act} remind={remind} />)}</ul>
          </section>)
      })}
      {q.total > PAGE && (
        <p className="row-btns">
          <button disabled={q.offset === 0} onClick={() => setOffset(q.offset - PAGE)}>Previous</button>
          <span className="muted small">{q.offset + 1} to {q.offset + q.items.length} of {q.total}</span>
          <button disabled={q.offset + q.items.length >= q.total} onClick={() => setOffset(q.offset + PAGE)}>Next</button>
        </p>)}
    </Panel>
  )
}

function Row({ item: i, user, act, remind }: { item: QueueItem; user: User; remind: (i: QueueItem, id: string) => Promise<void>; act: (path: string, body: unknown, ok: string) => Promise<void> }) {
  const lines = [...i.todos].sort((a, b) => Number(b.yours) - Number(a.yours))
  return (
    <li className={`q-row q-${i.status === 'todo' ? i.urgency : 'later'}`}>
      <div className="q-main">
        <div className="q-top">
          <a href={`#/case/${i.case_id}`}><b>{i.claim_number}</b></a>
          {i.status === 'todo' && i.urgency !== 'later' && <Pill tone={i.urgency === 'now' ? 'bad' : 'warn'}>{i.urgency === 'now' ? 'Do first' : 'Soon'}</Pill>}
          <span className="muted small" title={i.due ? `Due ${fmtTime(i.due)}` : undefined}>{[(i.claim_type || '').replace(/_/g, ' '), ...i.why].filter(Boolean).join(' · ')}</span>
        </div>
        <ul className="q-todos">
          {lines.slice(0, 3).map((t, n) => <li key={n} className={t.yours ? '' : 'muted'}>{t.text}{!t.yours && user.role !== 'auditor' && ' (someone else has to do this)'}
            {t.kind === 'chase' && t.yours && canWork(user) && <>{' '}<button className="link" onClick={() => remind(i, t.action_id!)}>Write reminder</button></>}</li>)}
          {lines.length > 3 && <li className="muted">and {lines.length - 3} more</li>}
          {i.waits.map((w, n) => <li key={`w${n}`} className="muted">{w.text}{w.days > 0 && `, ${w.days} day${w.days > 1 ? 's' : ''} so far`}</li>)}
        </ul>
      </div>
      <div className="q-side">
        <span className="muted small">{i.owner_name || 'Unassigned'}</span>
        {!i.owner && canWork(user) && i.status !== 'done' && <button onClick={() => act(`/cases/${i.case_id}/assign`, { owner: user.id }, `${i.claim_number} is yours.`)}>Take it</button>}
      </div>
    </li>
  )
}

/** Who has the case, and the ways this person may change that. */
export function Owner({ caseId, owner, user, readOnly, run }: { caseId: string; owner: string | null; user: User; readOnly: boolean
  run: (fn: () => Promise<unknown>, ok?: string) => Promise<unknown> }) {
  const [people, setPeople] = useState<{ id: string; name: string }[]>([])
  useEffect(() => { api('/owners').then(setPeople).catch(() => {}) }, [])
  const name = (id: string | null) => people.find((p) => p.id === id)?.name ?? id ?? 'Unassigned'
  const give = (to: string | null) => run(() => api(`/cases/${caseId}/assign`, { method: 'POST', body: { owner: to } }), to ? `${name(to)} has this case.` : 'Back on the shared list.')
  if (readOnly || !(user.role === 'senior_adjuster' || !owner || owner === user.id)) return <p className="case-meta">Handled by: {name(owner)}</p>
  if (!owner && user.role !== 'senior_adjuster') return <p className="case-meta">Unassigned <button onClick={() => give(user.id)}>Take it</button></p>
  return (
    <p className="case-meta"><label>Handled by{' '}
      <select value={owner ?? ''} onChange={(e) => give(e.target.value || null)}>
        <option value="">Unassigned</option>
        {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select></label></p>
  )
}
