import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { api, type Draft } from './api'
import { askEmail, isMailed } from './Mail'
import { EpiBadge, Panel, actionLabel, fmtValue } from './ui'

type Verdict = { statement: string; ok: boolean; reason: string; by: 'code' | 'reviewer' }
type Step = {
  seq: number; agent: string; kind: 'tool' | 'review'
  tool?: string; args?: Record<string, string>; why?: string; result?: string
  sent_back?: boolean; verdicts?: Verdict[]
}
type Finding = { statement: string; review: string; evidence: { source: string; quote: string }[] }
type NextStep = { action_type: string; params: Record<string, unknown>; reason: string }
type Run = {
  status: 'none' | 'running' | 'done' | 'failed'; goal?: string; error?: string; steps: Step[]; outdated?: boolean
  findings?: Finding[]; withheld?: number; next_steps?: NextStep[]; model_calls?: number
}
type RunFn = (fn: () => Promise<unknown>, ok?: string | ((r: any) => string)) => Promise<any>

const GOAL = 'Find what does not add up in this claim, and what should be checked next.'

const TOOL: Record<string, string> = {
  list_files: 'Listed the files', read_file: 'Read', look_at_photo: 'Looked at', search: 'Searched for', check_timeline: 'Checked the timeline',
}
const subject = (s: Step) => s.args?.file || (s.args?.query ? `“${s.args.query}”` : '')

export function Investigator({ caseId, asOf, readOnly, autoStart, onStarted, run: act }: {
  caseId: string; asOf?: string; readOnly: boolean; autoStart: boolean; onStarted: () => void; run: RunFn
}) {
  const [data, setData] = useState<Run | null>(null)
  const [goal, setGoal] = useState(GOAL)
  const [err, setErr] = useState('')
  const [starting, setStarting] = useState(false)
  const list = useRef<HTMLOListElement>(null)
  const running = data?.status === 'running'
  const count = data?.steps.length ?? 0

  const load = useCallback(() => api<Run>(`/cases/${caseId}/investigation${asOf ? `?as_of=${encodeURIComponent(asOf)}` : ''}`)
    .then(setData).catch((e) => setErr(e.message)), [caseId, asOf])

  useEffect(() => {
    load()
    if (asOf) return
    const id = setInterval(load, running ? 1000 : 4000)
    return () => clearInterval(id)
  }, [load, running, asOf])
  useEffect(() => { if (running && list.current) list.current.scrollTop = list.current.scrollHeight }, [running, count])

  const start = useCallback(async (text: string) => {
    setErr(''); setStarting(true)
    try { await api(`/cases/${caseId}/investigation`, { body: { goal: text } }); await load() }
    catch (e: any) { setErr(e.message) } finally { setStarting(false) }
  }, [caseId, load])

  useEffect(() => { if (autoStart) { onStarted(); start(GOAL) } }, [autoStart, onStarted, start])

  return (
    <Panel title="AI investigator" className="module-dark investigator">
      <p className="muted">It gets a goal and read-only tools, then chooses its own steps. A second AI agent challenges every finding, and code
        checks every quote. It has no tool to approve, decide or pay.</p>
      {!readOnly && (
        <form className="inv-goal" onSubmit={(e: FormEvent) => { e.preventDefault(); start(goal.trim()) }}>
          <input value={goal} minLength={5} maxLength={300} required onChange={(e) => setGoal(e.target.value)} aria-label="Goal for the investigator" />
          <button className="primary" type="submit" disabled={running || starting}>{running || starting ? 'Investigating…' : data?.status === 'done' ? 'Run again' : 'Investigate'}</button>
        </form>)}
      {err && <p className="notice" role="alert">{err}</p>}
      {data?.status === 'failed' && <p className="notice" role="alert">The investigation stopped. {data.error}</p>}
      {data?.outdated && data.status === 'done' && <p className="notice">New evidence has arrived since this run. Run it again to include it.</p>}

      {data && data.status !== 'none' && (
        <div className="inv-cols">
          <section aria-label="Steps">
            <h3>Steps it chose</h3>
            <ol ref={list} className="inv-steps" aria-live="polite">
              {data.steps.map((s) => s.kind === 'tool' ? (
                <li key={s.seq}>
                  <b>{TOOL[s.tool || ''] || s.tool} {subject(s)}</b>
                  {s.why && <div className="muted small">{s.why}</div>}
                  {s.tool === 'look_at_photo' && <q className="small">{s.result}</q>}
                </li>
              ) : (
                <li key={s.seq} className="inv-review">
                  <b>{s.sent_back ? 'Reviewer sent it back' : 'Reviewer finished'}</b>
                  <ul>{s.verdicts?.map((v, i) => (
                    <li key={i} className="small"><b>{v.ok ? 'Passed' : v.by === 'code' ? 'Failed the quote check' : 'Challenged'}:</b> {v.reason}</li>))}</ul>
                </li>))}
              {running && <li className="inv-busy">Thinking…</li>}
            </ol>
          </section>
          <section aria-label="Findings">
            <h3>Findings that survived review</h3>
            {running && <p className="muted">Findings appear here once the reviewer has checked them.</p>}
            {data.status === 'done' && (data.findings?.length ? (
              <ol className="inv-findings">{data.findings.map((f, i) => (
                <li key={i}>
                  <p>{f.statement}</p>
                  {f.evidence.map((q, j) => <div key={j} className="small"><span className="chip">{q.source === 'check_timeline' ? 'timeline' : q.source}</span> <q>{q.quote}</q></div>)}
                </li>))}</ol>
            ) : <p className="muted">No finding passed the checks, so none is shown.</p>)}
            {!!data.withheld && <p className="muted small">{data.withheld} finding{data.withheld > 1 ? 's' : ''} withheld because {data.withheld > 1 ? 'they' : 'it'} failed review.</p>}
            {!!data.next_steps?.length && <>
              <h3>Suggested next steps</h3>
              <ul className="inv-next">{data.next_steps.map((n, i) => (
                <li key={i}><div><b>{actionLabel(n.action_type)}{n.params.kind ? `: ${fmtValue(n.params.kind).replace(/_/g, ' ')}` : ''}</b>
                  {n.params.from ? <span className="muted"> from {fmtValue(n.params.from)}</span> : null}
                  <div className="muted small">{n.reason}</div></div>
                  {!readOnly && <button className="on-dark" onClick={() => act(async () => {
                    const message = isMailed(n.action_type) ? await askEmail(await api<Draft>(`/cases/${caseId}/draft`, { body: { action_type: n.action_type, params: n.params } })) : undefined
                    return message === null ? null : api(`/cases/${caseId}/actions`, { body: { action_type: n.action_type, params: n.params, message } })
                  },
                    (r) => !r ? 'Nothing was sent.' : r.deduplicated ? 'Already requested: no duplicate sent.' : r?.status === 'pending_approval' ? 'Proposed. It needs approval.' : 'Allowed by policy. Sending now: see Actions on the Overview tab.')}>Propose</button>}
                </li>))}</ul></>}
            {data.status === 'done' && <p className="muted small"><EpiBadge type="AI_INFERENCE" /> {data.model_calls} AI calls. Every step is in the audit trail.</p>}
          </section>
        </div>)}
    </Panel>
  )
}
