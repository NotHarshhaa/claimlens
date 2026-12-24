import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { api, type Action, type User } from './api'
import { usePublicDemo } from './usePublicDemo'
import { Empty, Panel, Status, actionLabel, askReason, fmtValue } from './ui'
import { MessageView } from './Mail'
import { Queue } from './Queue'

const canWork = (u: User) => ['adjuster', 'senior_adjuster', 'siu'].includes(u.role)

export function CasesPage({ user }: { user: User }) {
  const publicDemo = usePublicDemo()
  const [problems, setProblems] = useState<{ name: string; title: string; summary: string; line: string }[]>([])
  const [busy, setBusy] = useState('')  // which sample is loading
  const [err, setErr] = useState('')
  useEffect(() => { api('/admin/problem-claims').then(setProblems).catch(() => {}) }, [user.id])
  useEffect(() => { setErr('') }, [user.id])  // a new sign-in clears the last person's error

  async function loadSample(name = '') {
    setBusy(name || 'main'); setErr('')
    try {
      const r = await api<{ case_id: string }>(`/admin/load-sample${name && `?name=${name}`}`, { method: 'POST' })
      location.hash = `/case/${r.case_id}`
    } catch (e: any) { setErr(e.message) } finally { setBusy('') }
  }

  async function create(e: FormEvent<HTMLFormElement>) {
    e.preventDefault(); setErr('')
    const f = new FormData(e.currentTarget)
    try {
      const r = await api<{ case_id: string }>('/cases', { body: {
        claim_number: f.get('claim_number'), claim_type: f.get('claim_type'), policy_number: f.get('policy_number'),
        loss_time: f.get('loss_time'), loss_location: f.get('loss_location'), description: f.get('description') } })
      location.hash = `/case/${r.case_id}`
    } catch (e: any) { setErr(e.message) }
  }

  return (
    <div className="page">
      <div className="stage">
        <div><h1 className="display">Cases</h1>
          <p>What needs you first, why, and by when.</p></div>
        {canWork(user) && <button className="primary" disabled={!!busy} onClick={() => loadSample()}>
          {busy === 'main' ? 'Loading…' : 'Load sample case'}</button>}
      </div>
      {err && <p className="error">{err}</p>}
      <Queue key={user.id} user={user} />
      <div className="cols-2">
        <div>
        {canWork(user) && [['motor', 'Motor problem claims'], ['property', 'Property problem claims']].map(([line, title]) => problems.some((p) => p.line === line) && (
          <Panel key={line} title={title}>
            <p className="muted">Ready-made claims with known problems, to see what the app catches.</p>
            <ul className="problem-list">
              {problems.filter((p) => p.line === line).map((p) => (
                <li key={p.name}><div><b>{p.title}</b><p>{p.summary}</p></div>
                  <button disabled={!!busy} aria-label={`Load: ${p.title}`} onClick={() => loadSample(p.name)}>
                    {busy === p.name ? 'Loading…' : 'Load'}</button></li>
              ))}
            </ul>
          </Panel>))}
        </div>
        {canWork(user) && !publicDemo && (
          <Panel title="New claim (first notice of loss)">
            <form className="form" onSubmit={create}>
              <label>Claim number<input name="claim_number" required placeholder="CLM-2026-0200" /></label>
              <label>Claim type<select name="claim_type">
                <optgroup label="Motor"><option value="motor_collision">Motor collision</option><option value="theft">Vehicle theft</option></optgroup>
                <optgroup label="Property"><option value="property_fire">Fire</option><option value="property_flood">Flood</option>
                  <option value="property_theft">Break-in and theft</option><option value="property_structural">Structural damage</option>
                  <option value="property_damage">Other property damage</option></optgroup></select></label>
              <label>Policy number<input name="policy_number" required /></label>
              <label>Loss time (UTC)<input name="loss_time" type="datetime-local" required /></label>
              <label>Loss location<input name="loss_location" required /></label>
              <label>What happened<textarea name="description" rows={3} /></label>
              <button className="primary" type="submit">Open case</button>
            </form>
          </Panel>)}
      </div>
    </div>
  )
}

export function ApprovalsPage({ user }: { user: User }) {
  const [items, setItems] = useState<Action[]>([])
  const [msg, setMsg] = useState('')
  const load = useCallback(() => api<Action[]>('/approvals').then(setItems), [])
  useEffect(() => { load() }, [load])
  useEffect(() => { setMsg('') }, [user.id])  // a message belongs to the person who caused it

  async function decide(a: Action, approve: boolean) {
    const reason = approve ? undefined : await askReason(`Reject: ${actionLabel(a.action_type)}`)
    if (!approve && !reason) return
    try {
      await api(`/actions/${a.action_id}/${approve ? 'approve' : 'reject'}`, { body: { reason } })
      setMsg(`${approve ? 'Approved' : 'Rejected'}: ${actionLabel(a.action_type)}`)
      load()
    } catch (e: any) { setMsg(e.message) }
  }

  return (
    <div className="page">
      <div className="stage"><div><h1 className="display">Approvals</h1>
        <p>Actions that policy will not send without a person. You can't approve your own.</p></div></div>
      {msg && <p className="notice">{msg}</p>}
      <Panel title="Waiting for approval">
        {items.length === 0 ? <Empty>Nothing is waiting for approval.</Empty> : (
          <table className="table">
            <thead><tr><th>Case</th><th>Action</th><th>Details</th><th>Why approval</th><th>Proposed by</th><th /></tr></thead>
            <tbody>{items.map((a) => (
              <tr key={a.action_id}>
                <td><a href={`#/case/${a.case_id}`}>{a.claim_number}</a></td>
                <td>{actionLabel(a.action_type)}</td>
                <td className="muted">{Object.entries(a.params).map(([k, v]) => `${k}: ${fmtValue(v)}`).join(' · ')}<MessageView action={a} /></td>
                <td>Tier {a.policy.tier} · {a.policy.reason}</td>
                <td>{a.proposed_by}</td>
                <td className="right">{canWork(user) && <>
                  <button onClick={() => decide(a, true)}>Approve</button>{' '}
                  <button className="ghost" onClick={() => decide(a, false)}>Reject</button></>}</td>
              </tr>))}</tbody>
          </table>)}
      </Panel>
    </div>
  )
}

export function OpsPage({ user }: { user: User }) {
  const publicDemo = usePublicDemo()
  const [data, setData] = useState<{ deliveries: any[]; ledger: any[] }>({ deliveries: [], ledger: [] })
  const [metrics, setMetrics] = useState('')
  const [guards, setGuards] = useState<{ name: string; on: boolean; count: number; about: string }[]>([])
  const [msg, setMsg] = useState('')
  const load = useCallback(() => {
    api('/admin/deliveries').then(setData)
    api<string>('/metrics').then(setMetrics, () => setMetrics('Turned off here.'))
    api<typeof guards>('/admin/guardrails').then(setGuards, (e) => setMsg(e.message))
  }, [])
  useEffect(() => { load() }, [load])
  useEffect(() => { setMsg('') }, [user.id])  // a message belongs to the person who caused it

  async function fault(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    try {
      await api('/admin/faults', { body: { system: f.get('system'), failures: Number(f.get('failures')), mode: f.get('mode') } })
      setMsg(`Next ${f.get('failures')} call(s) to ${f.get('system')} will fail (${f.get('mode') === 'error' ? 'error' : 'response lost after the work is done'}).`)
    } catch (e: any) { setMsg(e.message) }
  }
  async function runJobs() {
    const r = await api<{ jobs_processed: number }>('/admin/run-worker', { method: 'POST' })
    setMsg(`Processed ${r.jobs_processed} queued job(s).`); load()
  }

  return (
    <div className="page">
      <div className="stage"><div><h1 className="display">Operations</h1>
        <p>Break a partner on purpose, then check that each one still acted only once.</p></div>
        {canWork(user) && <button className="on-dark" onClick={runJobs}>Process queued jobs now</button>}</div>
      {msg && <p className="notice">{msg}</p>}
      <div className="cols-2">
        <Panel title="Failure drill">
          {publicDemo ? <Empty>Turned off in the public demo.</Empty> : user.role !== 'senior_adjuster' ? <Empty>Sign in as Sam (senior adjuster) to inject failures.</Empty> : (
            <form className="form" onSubmit={fault}>
              <label>Partner system<select name="system">
                <option value="comms_hub">Comms hub (evidence requests)</option>
                <option value="analysis">Analysis service (weather lookup)</option>
                <option value="expert_panel">Expert panel</option><option value="payments">Payments</option></select></label>
              <label>Fail the next<input name="failures" type="number" min={0} max={10} defaultValue={3} /></label>
              <label>How it fails<select name="mode">
                <option value="error">Error before doing anything</option>
                <option value="lost_response">Does the work, then the response is lost</option></select></label>
              <button className="primary" type="submit">Arm failure</button>
            </form>)}
        </Panel>
        <Panel title="What partners received" actions={<button className="ghost" onClick={load}>Refresh</button>}>
          <p className="muted small">One row per request a partner actually received. Retries reuse the same key, so a partner never acts twice.</p>
          {data.deliveries.length === 0 ? <Empty>No external calls yet.</Empty> : (
            <table className="table"><thead><tr><th>System</th><th>Reference</th><th>Idempotency key</th></tr></thead>
              <tbody>{data.deliveries.map((d, i) => (
                <tr key={i}><td>{d.system}</td><td>{d.ref}</td><td className="mono">{d.idempotency_key.slice(0, 16)}…</td></tr>))}</tbody>
            </table>)}
        </Panel>
      </div>
      <Panel title="AI guardrails">
        <p className="muted small">Fixed code around the AI, not instructions to it. Counts are since this server started.</p>
        <table className="table"><thead><tr><th>Guardrail</th><th>What it covers</th><th>State</th><th className="right">Count</th></tr></thead>
          <tbody>{guards.map((g) => (
            <tr key={g.name}><td><b>{g.name}</b></td><td className="muted">{g.about}</td><td>{g.on ? 'On' : 'Off'}</td><td className="right">{g.count.toLocaleString()}</td></tr>))}</tbody>
        </table>
      </Panel>
      <div className="cols-2">
        <Panel title="Gateway ledger">
          {data.ledger.length === 0 ? <Empty>No actions executed yet.</Empty> : (
            <table className="table"><thead><tr><th>Action</th><th>Status</th><th>Attempts</th><th>Reference</th></tr></thead>
              <tbody>{data.ledger.map((l) => (
                <tr key={l.action_id}><td className="mono">{l.action_id}</td><td><Status value={l.status} /></td>
                  <td>{l.attempts}</td><td>{l.ref || '—'}</td></tr>))}</tbody>
            </table>)}
        </Panel>
        <Panel title="Metrics"><pre className="metrics">{metrics || '—'}</pre></Panel>
      </div>
    </div>
  )
}
