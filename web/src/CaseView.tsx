import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import { api, fileUrl, type Action, type AuditEvent, type CaseState, type Draft, type Epistemic, type Evidence, type Fact, type Hypothesis, type Message, type Ranked, type TimelineItem, type User } from './api'
import { EPI_TYPES, Empty, EpiBadge, Panel, Pill, Severity, Status, actionLabel, askReason, epiLabel, fmtTime, fmtValue, shortId } from './ui'
import { TimelinePlan } from './drawings'
import { Chat } from './Chat'
import { Investigator } from './Investigator'
import { Owner } from './Queue'
import { SummaryTab } from './Summary'
import { Contacts, MessageView, askEmail, isMailed } from './Mail'

type Tab = 'investigate' | 'hypotheses' | 'evidence' | 'policy' | 'decisions' | 'summary' | 'audit'
const canWork = (u: User) => ['adjuster', 'senior_adjuster', 'siu'].includes(u.role)

/** The late files belong to the sample claim, so they are only offered there. */
const isSample = (st: CaseState) => String(st.case.claim_number).startsWith('CLM-2026-0142')

const LATE_SAMPLES: [string, string, string][] = [
  ['dashcam_meta.json', 'Dashcam metadata', 'Dashcam metadata arrived.'],
  ['estimate_v2.json', 'Revised estimate', 'Revised estimate arrived and replaced v1. Affected checks re-ran.'],
  ['police_report.pdf', 'Police report', 'Police report arrived.'],
  ['invoice_v1.pdf', 'Repair invoice', 'Repair invoice arrived.'],
  ['expert_report.pdf', 'Expert report', 'Expert report arrived. Hypotheses re-weighed.'],
  ['dashcam.mp4', 'Dashcam video', 'Dashcam video arrived.'],
]

export function CaseView({ caseId, user }: { caseId: string; user: User }) {
  const [tab, setTab] = useState<Tab>('investigate')
  const [st, setSt] = useState<CaseState | null>(null)
  const [timeline, setTimeline] = useState<TimelineItem[]>([])
  const [ranked, setRanked] = useState<Ranked[]>([])
  const [hyps, setHyps] = useState<Hypothesis[]>([])
  const [events, setEvents] = useState<AuditEvent[]>([])
  const [asOfSeq, setAsOfSeq] = useState<number | null>(null)
  const [startAgent, setStartAgent] = useState(false)
  const agentStarted = useCallback(() => setStartAgent(false), [])
  const [toast, setToast] = useState<{ tone: string; text: string } | null>(null)

  const asOf = asOfSeq ? events.find((e) => e.seq === asOfSeq)?.recorded_at : undefined
  const q = asOf ? `?as_of=${encodeURIComponent(asOf)}` : ''

  const load = useCallback(async () => {
    const [s, t, ev, h] = await Promise.all([
      api<CaseState>(`/cases/${caseId}${q}`), api<TimelineItem[]>(`/cases/${caseId}/timeline${q}`),
      api<AuditEvent[]>(`/cases/${caseId}/audit`), api<Hypothesis[]>(`/cases/${caseId}/hypotheses${q}`)])
    setSt(s); setTimeline(t); setEvents(ev); setHyps(h)
    setRanked(asOf ? [] : await api<Ranked[]>(`/cases/${caseId}/next-actions`))
  }, [caseId, q, asOf])

  useEffect(() => {
    load().catch((e) => setToast({ tone: 'bad', text: e.message }))
    if (asOf) return
    const id = setInterval(() => load().catch(() => {}), 4000)
    return () => clearInterval(id)
  }, [load, asOf])

  useEffect(() => {
    if (!toast) return
    const id = setTimeout(() => setToast(null), 6000)
    return () => clearTimeout(id)
  }, [toast])

  const run = useCallback(async (fn: () => Promise<unknown>, ok?: string | ((r: any) => string)) => {
    try {
      const r: any = await fn()
      await api('/admin/run-worker', { method: 'POST' }).catch(() => {})
      await load()
      setToast({ tone: 'ok', text: typeof ok === 'function' ? ok(r) : typeof ok === 'string' ? ok : r?.message || 'Done' })
      return r
    } catch (e: any) {
      setToast({ tone: 'bad', text: e.message }); await load().catch(() => {})
    }
  }, [load])

  async function resume(a: Action) {
    let message: Message | null | undefined
    if (isMailed(a.action_type)) {
      try { message = await askEmail(await api<Draft>(`/actions/${a.action_id}/draft`)) } catch (e: any) { setToast({ tone: 'bad', text: e.message }); return }
      if (!message) return
    }
    await run(() => api(`/actions/${a.action_id}/resume`, { method: 'POST', body: { message } }), 'Trying again. See Actions for its status.')
  }

  if (!st) return <div className="page"><p className="muted">Loading case…</p></div>
  const c = st.case
  const readOnly = !!asOf || !canWork(user)
  const failed = Object.values(st.actions).filter((a) => a.status === 'failed')
  const unread = Object.values(st.evidence).filter((e) => e.status === 'active' && e.read_problems?.length)
  const toConfirm = [...new Set(st.facts.filter((f) => f.unconfirmed && f.status === 'current').map((f) => f.evidence_id))].filter((id) => !unread.some((e) => e.evidence_id === id))
  const nameOf = (id: string) => st.evidence[id]?.filename || shortId(id)
  const awaiting = Object.values(st.actions).filter((a) => a.status === 'pending_approval').length
  const unknown = st.what_we_dont_know

  return (
    <div className="page">
      <div className="case-hero">
        <div className="case-top">
          <div>
            <p className="eyebrow">{(c.claim_type || '').replace(/_/g, ' ')}, policy {c.policy_number}</p>
            <h1 className="display">{c.claim_number}</h1>
            <p className="case-meta">Loss reported {fmtTime(c.loss_time)}, {c.loss_location}</p>
            <Owner caseId={caseId} owner={st.owner} user={user} readOnly={readOnly} run={run} />
          </div>
          <dl className="unknowns" aria-label="What we don't know">
            <div className={unknown.open_contradictions > 0 ? 'look' : ''}><dt>contradictions</dt><dd>{unknown.open_contradictions}</dd></div>
            <div><dt>missing evidence</dt><dd>{unknown.open_gaps}</dd></div>
            <div className={awaiting > 0 ? 'look' : ''}><dt>awaiting approval</dt><dd>{awaiting}</dd></div>
            <div><dt>human decisions</dt><dd>{st.decisions.length}</dd></div>
          </dl>
        </div>
        <JourneyBar st={st} events={events} timeline={timeline} hyps={hyps} onJump={setTab} />
      </div>

      <TimeTravel events={events} seq={asOfSeq} onChange={setAsOfSeq} />

      {asOf && <p className="banner replay">Viewing the case as the system knew it at {fmtTime(asOf)} (event {asOfSeq}). Read-only.</p>}
      {!asOf && failed.map((a) => (
        <p key={a.action_id} className="banner bad">
          <b>Needs attention:</b> {actionLabel(a.action_type)} {a.maybe_sent ? 'may or may not have arrived' : 'failed'} ({a.error}).
          {canWork(user) && <button onClick={() => resume(a)}>{isMailed(a.action_type) ? 'Check and send again' : 'Resume'}</button>}
        </p>))}
      {!asOf && st.checks_failed && (
        <p className="banner bad"><b>Checks did not finish:</b> the findings below may be out of date. Add or correct a file to run them again.</p>)}
      {!asOf && unread.map((e) => (
        <p key={e.evidence_id} className={`banner ${e.unreadable ? 'bad' : 'warn'}`}>
          <span><b>{e.unreadable ? 'Could not read' : 'Only partly read'} {e.filename}.</b> {e.read_problems!.join('. ')}. A person needs to check it.</span>
          {canWork(user) && <button onClick={() => setTab('evidence')}>Check it</button>}
          {canWork(user) && e.can_retry && <button onClick={() => run(() => api(`/cases/${caseId}/evidence/${e.evidence_id}/retry`, { method: 'POST' }), 'Reading the file again.')}>Try again</button>}
        </p>))}
      {!asOf && toConfirm.length > 0 && (
        <p className="banner warn"><span><b>Please confirm:</b> values in {toConfirm.map(nameOf).join(', ')} were read from a scan or by the AI, and may be misread.</span>
          <button onClick={() => setTab('evidence')}>Compare with the file</button></p>)}
      {!asOf && st.review_required.map((r, i) => (
        <p key={i} className="banner warn"><b>Decision needs review:</b> evidence {nameOf(r.evidence_id)} it relied on is now {r.evidence_status}
          {r.replaced_by && <> (replaced by {nameOf(r.replaced_by)})</>}. The decision itself was not changed.</p>))}

      <div className="tabs" role="tablist">
        {([['investigate', '1. Overview'], ['evidence', `2. Evidence (${Object.keys(st.evidence).length})`],
          ['hypotheses', `3. Hypotheses (${hyps.length})`], ['policy', '4. AI agents'],
          ['decisions', `5. Decisions (${st.decisions.length})`], ['summary', '6. Summary'], ['audit', `7. Audit (${events.length})`]] as [Tab, string][]).map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{label}</button>))}
      </div>

      {toast && <p className={`toast ${toast.tone}`} role="status" onClick={() => setToast(null)}>{toast.text}</p>}

      {tab === 'investigate' && <Investigate st={st} timeline={timeline} ranked={ranked} user={user} readOnly={readOnly}
        caseId={caseId} run={run} nameOf={nameOf} onInvestigate={() => { setStartAgent(true); setTab('policy') }} />}
      {tab === 'hypotheses' && <HypothesesTab hyps={hyps} caseId={caseId} readOnly={readOnly} run={run} nameOf={nameOf} />}
      {tab === 'evidence' && <EvidenceTab st={st} caseId={caseId} readOnly={readOnly} run={run} nameOf={nameOf} />}
      {tab === 'policy' && (
        <div className="stack">
          <Investigator caseId={caseId} asOf={asOf} readOnly={readOnly} autoStart={startAgent} onStarted={agentStarted} run={run} />
          <PolicyAgentsTab caseId={caseId} nameOf={nameOf} />
        </div>)}
      {tab === 'decisions' && <DecisionsTab st={st} caseId={caseId} readOnly={readOnly} run={run} user={user} nameOf={nameOf} />}
      {tab === 'summary' && <SummaryTab key={`${caseId}${user.id}`} caseId={caseId} seq={st.as_of_seq} asOf={asOf} readOnly={readOnly} user={user} onSigned={load} />}
      {tab === 'audit' && <AuditTab events={events} caseId={caseId} onReplay={(s) => setAsOfSeq(s)} />}

      <Chat key={caseId} caseId={caseId} asOf={asOf} onAnswer={() => { load().catch(() => {}) }} />
    </div>
  )
}

function JourneyBar({ st, events, timeline, hyps, onJump }:
  { st: CaseState; events: AuditEvent[]; timeline: TimelineItem[]; hyps: Hypothesis[]; onJump: (t: Tab) => void }) {
  const hasEv = Object.keys(st.evidence).length > 0
  const hasIssues = Object.keys(st.issues).length > 0
  const hasActions = Object.keys(st.actions).length > 0
  const hasDecisions = st.decisions.length > 0
  const steps: { num: string; label: string; done: boolean; tab: Tab }[] = [
    { num: '01', label: 'Claim received', done: events.some((e) => e.type === 'case.created'), tab: 'investigate' },
    { num: '02', label: 'Evidence ingested', done: hasEv, tab: 'evidence' },
    { num: '03', label: 'Timeline built', done: timeline.length > 1, tab: 'investigate' },
    { num: '04', label: 'Sources & policy', done: hyps.length > 0, tab: 'policy' },
    { num: '05', label: 'Contradictions', done: hasIssues, tab: 'investigate' },
    { num: '06', label: 'Hypotheses', done: hyps.some((h) => h.assessments.length > 0), tab: 'hypotheses' },
    { num: '07', label: hasDecisions ? 'Human decided' : 'Actions / Decision', done: hasActions || hasDecisions, tab: hasDecisions ? 'decisions' : 'investigate' },
  ]
  const firstPending = steps.findIndex((s) => !s.done)
  return (
    <nav className="journey" aria-label="Claim investigation journey">
      {steps.map((s, idx) => (
        <button key={s.num} className={`j-step ${s.done ? 'done' : idx === firstPending ? 'now' : ''}`}
          onClick={() => onJump(s.tab)}>
          <span className="j-num">{s.done ? '✓' : s.num}</span>
          <span className="j-label">{s.label}</span>
        </button>
      ))}
    </nav>
  )
}

function TimeTravel({ events, seq, onChange }: { events: AuditEvent[]; seq: number | null; onChange: (s: number | null) => void }) {
  if (events.length < 2) return null
  const max = events[events.length - 1].seq
  const cur = seq ?? max
  const ev = events[cur - 1]
  return (
    <div className={`timetravel ${seq ? 'active' : ''}`}>
      <label htmlFor="asof">Time-travel</label>
      <div className="ruler">
        <div className="ticks" aria-hidden="true">
          {events.map((e) => <i key={e.seq} className={`tick-${e.epistemic_type} ${e.seq > cur ? 'ahead' : ''}`}
            style={{ left: `${((e.seq - 1) / (max - 1)) * 100}%` }} />)}
        </div>
        <input id="asof" type="range" min={1} max={max} value={cur} aria-valuetext={`Event ${cur} of ${max}`} onChange={(e) => {
          const v = Number(e.target.value); onChange(v === max ? null : v) }} />
      </div>
      <span className="tt-label">{seq ? `Event #${cur}/${max} · ${summarise(ev)}` : `Live (event #${max})`}</span>
      {seq && <button className="ghost" onClick={() => onChange(null)}>Back to live</button>}
    </div>
  )
}

type RunFn = (fn: () => Promise<unknown>, ok?: string | ((r: any) => string)) => Promise<any>

function Investigate({ st, timeline, ranked, user, readOnly, caseId, run, nameOf, onInvestigate }:
  { st: CaseState; timeline: TimelineItem[]; ranked: Ranked[]; user: User; readOnly: boolean; caseId: string; run: RunFn; nameOf: (id: string) => string; onInvestigate: () => void }) {
  const [showResolved, setShowResolved] = useState(false)
  const [note, setNote] = useState('')
  const issues = Object.values(st.issues)
  const open = issues.filter((i) => i.status === 'open').sort((a, b) => sevRank(b.severity) - sevRank(a.severity))
  const resolved = issues.filter((i) => i.status === 'resolved')
  const actions = Object.values(st.actions).reverse()

  async function propose(r: Ranked) {
    const say = (res: any) =>
      res?.deduplicated ? 'Already requested: no duplicate sent.'
      : res?.status === 'approved' ? `${actionLabel(r.action_type)}: allowed automatically by policy. Sending now: see Actions for its status.`
      : res?.status === 'pending_approval' ? `${actionLabel(r.action_type)}: needs tier ${res.policy?.tier} approval.`
      : `${actionLabel(r.action_type)} proposed.`
    let message: Message | null | undefined
    if (isMailed(r.action_type)) {
      try { message = await askEmail(await api<Draft>(`/cases/${caseId}/draft`, { body: { action_type: r.action_type, params: r.params } })) } catch (e: any) { setNote(e.message); return }
      if (!message) return
    }
    const res = await run(() => api(`/cases/${caseId}/actions`, { body: { action_type: r.action_type, params: r.params, message } }), say)
    if (res) setNote(say(res))
  }

  const remainingLate = LATE_SAMPLES.filter(([name]) => !Object.values(st.evidence).some((e) => e.filename === name))

  return (
    <div className="grid-inv">
      {!readOnly && isSample(st) && remainingLate.length > 0 && (
        <div className="demo-strip span-12">
          <div>
            <b>New evidence:</b> add a late-arriving file and watch contradictions, hypotheses, and policy clauses update live.
          </div>
          <div className="demo-btns">
            {remainingLate.map(([name, label, ok]) => (
              <button key={name} className="ghost"
                onClick={() => run(() => api(`/cases/${caseId}/sample-evidence`, { body: { name } }), ok)}>
                + {label}
              </button>
            ))}
          </div>
        </div>
      )}
      {!readOnly && (
        <div className="inv-call span-12">
          <div><b>AI investigator</b><span>Give the claim to an AI agent. It looks at the photos, reads the files and chooses its own steps.</span></div>
          <button className="primary" onClick={onInvestigate}>Investigate this claim</button>
        </div>)}
      <Panel title="Timeline" className="span-12 module-blue" actions={<span className="small">In time order, not to scale</span>}>
        {timeline.length === 0 ? <Empty>No dated evidence yet.</Empty> : <TimelinePlan items={timeline} nameOf={nameOf} />}
      </Panel>

      <div className="span-7 stack">
        <Panel title="Next best actions" className="module-dark">
          {readOnly && st && ranked.length === 0 ? <Empty>Recommendations are shown for the live case only.</Empty> :
            ranked.length === 0 ? <Empty>Nothing to recommend: every open issue already has a request in flight.</Empty> : (
            <ol className="nba">
              {ranked.slice(0, 5).map((r, i) => (
                <li key={r.semantic_key}>
                  <span className="rank">{i + 1}</span>
                  <div className="nba-body">
                    <div className="nba-title">{actionLabel(r.action_type)}{r.params.kind ? `: ${fmtValue(r.params.kind).replace('_', ' ')}` : ''}
                      {r.params.from ? <span className="muted"> from {fmtValue(r.params.from)}</span> : null}</div>
                    <div className="muted small">{fmtValue(r.params.reason ?? r.params.analysis ?? '')}</div>
                    <div className="small why">Why: {r.explanation.replace(/evv_\w+/g, (m) => nameOf(m))}</div>
                  </div>
                  <div className="nba-side"><span className="score">score {r.score}</span>
                    {!readOnly && <button className={i === 0 ? 'primary' : 'on-dark'} onClick={() => propose(r)}>{isMailed(r.action_type) ? 'Write request' : 'Propose'}</button>}</div>
                </li>))}
            </ol>)}
          {note && <p className="notice">{note}</p>}
          <p className="muted small">Ranked by severity, issues addressed, deadline and cost. A request already in flight is never suggested twice.</p>
        </Panel>

        <Panel title="Actions">
          {actions.length === 0 ? <Empty>No actions yet.</Empty> : (
            <ul className="actions">
              {actions.map((a) => (
                <li key={a.action_id}>
                  <div className="act-top"><b>{actionLabel(a.action_type)}</b><Status value={a.status} /></div>
                  <div className="muted small">{Object.entries(a.params).filter(([k]) => k !== 'reason').map(([k, v]) => `${k}: ${fmtValue(v)}`).join(' · ')}</div>
                  <div className="small">Policy: {a.policy.verdict === 'auto' ? 'allowed automatically' : `tier ${a.policy.tier} approval`} ({a.policy.reason})
                    {a.approved_by && <> · approved by {a.approved_by}</>}{a.resumed_by && <> · resumed by {a.resumed_by}</>}{a.external_ref && <> · ref {a.external_ref}</>}</div>
                  <MessageView action={a} />
                  {a.status === 'pending_approval' && !readOnly && (
                    <div className="row-btns">
                      <button className="primary" onClick={() => run(() => api(`/actions/${a.action_id}/approve`, { body: {} }), 'Approved and sent to the gateway.')}>Approve</button>
                      <button className="ghost" onClick={async () => {
                        const reason = await askReason(`Reject: ${actionLabel(a.action_type)}`)
                        if (reason) run(() => api(`/actions/${a.action_id}/reject`, { body: { reason } }), 'Rejected.')
                      }}>Reject</button>
                      {a.proposed_by === user.id && <span className="muted small">You proposed this, so someone else must approve it.</span>}
                    </div>)}
                </li>))}
            </ul>)}
        </Panel>
        <Contacts caseId={caseId} contacts={st.contacts} user={user} readOnly={readOnly} run={run} />
      </div>
      <div className="span-5">
        <Panel title="What we don't know" className="module-warm"
          actions={resolved.length > 0 && <button className="ghost" onClick={() => setShowResolved(!showResolved)}>
            {showResolved ? 'Hide' : 'Show'} {resolved.length} resolved</button>}>
          {open.length === 0 ? <Empty>No open contradictions or gaps.</Empty> : (
            <ul className="issues">
              {open.map((i) => (
                <li key={i.key}>
                  <div className="issue-top"><Severity level={i.severity} /><span className="issue-type">{issueType(i.type)}</span></div>
                  <div className="issue-title">{i.title}</div>
                  {!!i.detail?.unconfirmed && <div className="small">Based on values nobody has confirmed yet, so it may be a misreading.</div>}
                  {i.evidence.length > 0 && <div className="chips">{i.evidence.map((e) => <span key={e} className="chip">{nameOf(e)}</span>)}</div>}
                  <div className="issue-foot"><EpiBadge type="AI_INFERENCE" /><span className="muted small">rule {i.key.split(':')[0]}</span></div>
                </li>))}
            </ul>)}
          {showResolved && <ul className="issues resolved">{resolved.map((i) => (
            <li key={i.key}><div className="issue-top"><Status value="resolved" /></div><div className="issue-title">{i.title}</div>
              <div className="muted small">{i.resolved_reason?.replace(/evv_\w+/, (m) => nameOf(m))}</div></li>))}</ul>}
        </Panel>
      </div>
    </div>
  )
}

const LEVEL: Record<string, [string, string]> = {
  strong_support: ['Strong support', 'ok'], some_support: ['Some support', 'info'], contested: ['Contested', 'warn'],
  contradicted: ['Contradicted', 'bad'], untested: ['Untested', 'muted'],
}
function Level({ value }: { value: string | null }) {
  const [label, tone] = LEVEL[value || ''] || ['New', 'muted']
  return <Pill tone={tone}>{label}</Pill>
}
const REVIEW: Record<string, string> = { favoured: 'Favoured', set_aside: 'Set aside', open: 'Open' }

function HypothesesTab({ hyps, caseId, readOnly, run, nameOf }:
  { hyps: Hypothesis[]; caseId: string; readOnly: boolean; run: RunFn; nameOf: (id: string) => string }) {
  if (hyps.length === 0) return <Empty>No hypotheses yet: they appear once evidence has been evaluated.</Empty>
  const rows = [...new Set(hyps.flatMap((h) => h.assessments.map((a) => a.evidence_id)))]
  const cell = (h: Hypothesis, e: string) => h.assessments.filter((a) => a.evidence_id === e)
  const changes = hyps.flatMap((h) => h.history.map((c) => ({ ...c, id: h.id, title: h.title })))
    .filter((c) => c.from_level !== c.to_level || c.added.length > 0 || c.removed.length > 0)
    .sort((a, b) => b.seq - a.seq)
  const review = async (h: Hypothesis, status: string) => {
    const reason = await askReason(`Mark ${h.id} as ${REVIEW[status].toLowerCase()}`)
    if (reason) run(() => api(`/cases/${caseId}/hypotheses/${h.id}/review`, { body: { status, reason } }),
      `${h.id} marked ${REVIEW[status].toLowerCase()}. Recorded as your input; it decides nothing.`)
  }

  return (
    <div className="hyp">
      <p className="banner info">Competing explanations, weighed by rules against the evidence. Support levels are labels, not
        probabilities, and none of this is a decision. Fraud is never a hypothesis here: only SIU decides fraud.</p>
      <div className="hyp-cards">
        {hyps.map((h) => (
          <section key={h.id} className={`panel hyp-card lvl-${h.level}`}>
            <header className="panel-head"><h2><span className="hid">{h.id}</span> {h.title}</h2><Level value={h.level} /></header>
            <div className="panel-body">
              <p className="small">{h.statement}</p>
              <div className="weigh" aria-hidden="true">{Array.from({ length: h.supports }, (_, i) => <i key={`f${i}`} className="w-for" />)}
                {Array.from({ length: h.weakens }, (_, i) => <i key={`a${i}`} className="w-against" />)}</div>
              <p className="hyp-count"><span className="for">▲ {h.supports} for</span> <span className="against">▼ {h.weakens} against</span></p>
              {h.open_questions.length > 0 && <><div className="label">Open questions</div>
                <ul className="small qlist">{h.open_questions.map((q) => <li key={q}>{q}</li>)}</ul></>}
              {(h.awaiting || []).length > 0 && <><div className="label">Waiting for</div>
                <ul className="small qlist">{h.awaiting!.map((a) => <li key={a.action_id}>{actionLabel(a.action_type)}
                  {a.params.kind ? `: ${fmtValue(a.params.kind).replace('_', ' ')}` : ''} <Status value={a.status} /></li>)}</ul></>}
              {h.review && <p className="small review"><EpiBadge type="USER_INPUT" /> {REVIEW[h.review.status]} by {h.review.actor}: {h.review.reason}</p>}
              {!readOnly && <div className="row-btns">
                {h.review?.status !== 'favoured' && <button className="ghost" onClick={() => review(h, 'favoured')}>Favour</button>}
                {h.review?.status !== 'set_aside' && <button className="ghost" onClick={() => review(h, 'set_aside')}>Set aside</button>}
                {h.review && h.review.status !== 'open' && <button className="ghost" onClick={() => review(h, 'open')}>Reopen</button>}
              </div>}
            </div>
          </section>))}
      </div>

      <Panel title="Evidence for and against each hypothesis">
        <div className="table-scroll"><table className="table hyp-matrix">
          <thead><tr><th>Evidence</th>{hyps.map((h) => <th key={h.id}>{h.id} · {h.title}</th>)}</tr></thead>
          <tbody>{rows.map((e) => (
            <tr key={e}><td><span className="chip">{nameOf(e)}</span></td>
              {hyps.map((h) => <td key={h.id}>{cell(h, e).map((a, i) => (
                <div key={i} className={`eff ${a.effect}`}><b>{a.effect === 'supports' ? '▲ For' : '▼ Against'}</b>{a.weight > 1 && <span className="muted"> ×{a.weight}</span>}
                  <div className="small">{a.reason}</div></div>))}</td>)}
            </tr>))}</tbody>
        </table></div>
        <p className="muted small">Each cell is an inference from a named rule over extracted facts <EpiBadge type="AI_INFERENCE" />. Dashcam timing counts double.</p>
      </Panel>

      <Panel title="How the hypotheses changed">
        <ol className="hyp-log">{changes.map((c, i) => (
          <li key={i}><time>{fmtTime(c.recorded_at)}</time> <b>{c.id}</b> {c.title}: {c.from_level === null || c.from_level === c.to_level ? <Level value={c.to_level} /> :
            <><Level value={c.from_level} /> → <Level value={c.to_level} /></>}
            <span className="muted small"> {c.from_level === null ? ' when the case opened' : <> after {c.trigger.startsWith('evv_') ? nameOf(c.trigger) : c.trigger}</>}
              {c.from_level === c.to_level && ' (level unchanged)'}</span>
            {c.added.map((r) => <div key={r} className="small for">+ {r}</div>)}
            {c.removed.map((r) => <div key={r} className="small against">− {r}</div>)}
          </li>))}</ol>
      </Panel>
    </div>
  )
}

const sevRank = (s: string) => ({ high: 3, medium: 2, low: 1 }[s] || 0)
const issueType = (t: string) => ({
  'contradiction.temporal': 'Time contradiction', 'contradiction.spatial': 'Location contradiction',
  'contradiction.quantum': 'Amount contradiction', 'contradiction.narrative': 'Accounts disagree',
  'contradiction.cross_system': 'Systems disagree', 'gap.missing_required': 'Missing evidence',
  'attention.unread': 'Needs a person', 'attention.unconfirmed': 'To confirm', 'attention.check_failed': 'Check did not run',
  duplicate: 'Duplicate', anomaly: 'Indicator' } as Record<string, string>)[t] || t

function EvidenceTab({ st, caseId, readOnly, run, nameOf }:
  { st: CaseState; caseId: string; readOnly: boolean; run: RunFn; nameOf: (id: string) => string }) {
  const list = Object.values(st.evidence).reverse()
  const active = list.filter((e) => e.status === 'active')
  const [sending, setSending] = useState(false)
  const hasDashcam = list.some((e) => e.kind === 'video_metadata')
  const hasRevised = list.some((e) => e.filename === 'estimate_v2.json')

  async function upload(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    if (!form.get('supersedes')) form.delete('supersedes')
    const el = e.currentTarget
    setSending(true)  // the form is locked while a file is sent, so clearing it cannot undo a new choice
    try {
      const r = await run(() => api(`/cases/${caseId}/evidence`, { form }), 'Evidence received. Extraction and re-checks queued.')
      if (r) el.reset()
    } finally { setSending(false) }
  }

  return (
    <div className="stack">
      {!readOnly && (
        <Panel title="Add evidence">
          <div className="add-ev">
            <form className="form inline" onSubmit={upload}>
              <label>Type<select name="kind" required disabled={sending} defaultValue=""><option value="" disabled>Choose a type</option>
                {['photo', 'video_metadata', 'estimate', 'invoice', 'policy', 'witness_statement', 'expert_report',
                  'police_report', 'fire_report', 'valuation', 'item_list', 'policy_wording', 'claim_form', 'photo_damage_tags'].map((k) => <option key={k} value={k}>{k.replace(/_/g, ' ')}</option>)}
              </select></label>
              <label>File<input name="file" type="file" required disabled={sending} /></label>
              <label>Corrects<select name="supersedes" disabled={sending}><option value="">Nothing (new evidence)</option>
                {active.map((e) => <option key={e.evidence_id} value={e.evidence_id}>{e.filename}</option>)}</select></label>
              <button className="primary" type="submit" disabled={sending}>{sending ? 'Uploading…' : 'Upload'}</button>
            </form>
            {isSample(st) && <div className="late">
              <span className="muted small">Late evidence</span>
              <button disabled={hasDashcam} onClick={() => run(() => api(`/cases/${caseId}/sample-evidence`, { body: { name: 'dashcam_meta.json' } }), 'Dashcam metadata arrived.')}>Dashcam footage arrives</button>
              <button disabled={hasRevised} onClick={() => run(() => api(`/cases/${caseId}/sample-evidence`, { body: { name: 'estimate_v2.json' } }), 'Revised estimate arrived and replaced v1. Affected checks re-ran.')}>Revised estimate arrives</button>
              {([['police_report.pdf', 'Police report arrives', 'Police report arrived.'],
                ['invoice_v1.pdf', 'Invoice arrives', 'Repair invoice arrived.'],
                ['expert_report.pdf', 'Expert report arrives', 'Expert report arrived. Hypotheses re-weighed.'],
                ['dashcam.mp4', 'Dashcam video arrives', 'Dashcam video arrived.']] as [string, string, string][]).map(([name, label, ok]) => (
                <button key={name} disabled={Object.values(st.evidence).some((x) => x.filename === name)}
                  onClick={() => run(() => api(`/cases/${caseId}/sample-evidence`, { body: { name } }), ok)}>{label}</button>))}
            </div>}
          </div>
        </Panel>)}
      <div className="ev-grid">
        {list.map((e) => {
          const facts = st.facts.filter((f) => f.evidence_id === e.evidence_id && f.field !== 'phash' && f.status !== 'replaced')
          const waiting = !readOnly && e.status === 'active' && (!!e.read_problems?.length || facts.some((f) => f.unconfirmed))
          const seen = st.inferences.find((i) => i.evidence_id === e.evidence_id && i.field === 'visible_damage')
          return (
            <article key={e.evidence_id} className={`ev-card ${e.status !== 'active' ? 'old' : ''}`}>
              {e.kind === 'photo' ? <Thumb id={e.evidence_id} alt={`Claim photo ${e.filename}`} /> : <div className="ev-icon"><span>{e.filename.split('.').pop()}</span></div>}
              <div className="ev-body">
                <div className="ev-top"><b>{e.filename}</b><Status value={e.status === 'active' && e.read_problems?.length ? (e.unreadable ? 'unreadable' : 'partly_read') : e.status} /></div>
                <div className="muted small">{e.kind.replace(/_/g, ' ')} · from {e.source?.system} · {fmtTime(e.recorded_at)}</div>
                {e.superseded_by && <div className="small">Replaced by {nameOf(e.superseded_by)}</div>}
                {e.supersedes && <div className="small">Corrects {nameOf(e.supersedes)}</div>}
                {e.duplicate_of && <div className="small">Same file as {nameOf(e.duplicate_of)}: kept, not counted twice</div>}
                {seen && (
                  <div className="seen"><div className="label">What the AI sees <EpiBadge type="AI_INFERENCE" /></div>
                    {seen.damage?.length ? <ul>{seen.damage.map((d) => <li key={d.part}><b>{d.part.replace(/_/g, ' ')}</b>{d.note && `: ${d.note}`}</li>)}</ul> : <p className="small">No damage visible.</p>}
                  </div>)}
                {e.confirmed_by && <div className="small">Checked by {e.confirmed_by}{e.confirm_note && `: ${e.confirm_note}`}</div>}
                {waiting ? <ConfirmForm key={facts.length} e={e} facts={facts} caseId={caseId} run={run} /> : facts.length > 0 && (
                  <dl className="facts">{facts.map((f, i) => (
                    <div key={i}><dt>{f.field.replace(/_/g, ' ')}</dt>
                      <dd>{fmtValue(f.value)}{f.quote && <q>{f.quote}</q>}</dd></div>))}</dl>)}
                <div className="mono small muted">sha256 {e.sha256.slice(0, 12)}…</div>
              </div>
            </article>)
        })}
      </div>
    </div>
  )
}

// Compare what was read with the file itself. Only changed boxes are sent; everything else is confirmed as it stands.
function ConfirmForm({ e, facts, caseId, run }: { e: Evidence; facts: Fact[]; caseId: string; run: RunFn }) {
  const [err, setErr] = useState('')
  const text = (v: unknown) => Array.isArray(v) ? v.join(', ') : typeof v === 'boolean' ? (v ? 'yes' : 'no') : String(v ?? '')
  const rows = [...facts.map((f) => ({ field: f.field, value: text(f.value), quote: f.quote, sure: !f.unconfirmed })),
    ...(e.missing || []).map((field) => ({ field, value: '', quote: null, sure: false }))]

  async function save(ev: FormEvent<HTMLFormElement>) {
    ev.preventDefault(); setErr('')
    const form = new FormData(ev.currentTarget)
    const values: Record<string, string> = {}
    for (const r of rows) {
      const v = String(form.get(r.field) ?? r.value).trim()
      if (v !== r.value) values[r.field] = v
    }
    await run(() => api(`/cases/${caseId}/evidence/${e.evidence_id}/confirm`, { body: { values, note: form.get('note') || null } })
      .catch((x) => { setErr(x.message); throw x }), 'Confirmed. Checks ran again.')
  }

  async function openFile() {
    const url = await fileUrl(e.evidence_id).catch((x) => { setErr(x.message); return '' })
    if (url) window.open(url, '_blank')
  }

  return (
    <form className="confirm form" onSubmit={save} aria-label={`Check ${e.filename}`}>
      {!!e.read_problems?.length && <p className="small">{e.read_problems.join('. ')}.</p>}
      {rows.map((r) => (
        <label key={r.field}>{r.field.replace(/_/g, ' ')}{r.sure ? '' : r.quote ? ' (to confirm)' : r.value ? ' (to confirm)' : ' (not found)'}
          {r.sure ? <output>{r.value}</output> : <input name={r.field} defaultValue={r.value} />}
          {!r.sure && r.quote && <q>{r.quote}</q>}</label>))}
      <label>Note (needed if something cannot be filled in)<input name="note" /></label>
      {err && <p className="error" role="alert">{err}</p>}
      <div className="row-btns"><button type="button" className="ghost" onClick={openFile}>Open the file</button>
        <button className="primary" type="submit">I checked these</button></div>
    </form>
  )
}

function Thumb({ id, alt }: { id: string; alt: string }) {
  const [src, setSrc] = useState('')
  useEffect(() => {
    let url = ''
    fileUrl(id).then((u) => { url = u; setSrc(u) }).catch(() => {})
    return () => { if (url) URL.revokeObjectURL(url) }
  }, [id])
  return src ? <img className="thumb" src={src} alt={alt} /> : <div className="thumb" />
}

function DecisionsTab({ st, caseId, readOnly, run, user, nameOf }:
  { st: CaseState; caseId: string; readOnly: boolean; run: RunFn; user: User; nameOf: (id: string) => string }) {
  const active = Object.values(st.evidence).filter((e) => e.status === 'active')
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    const amount = f.get('amount') ? Number(f.get('amount')) : null
    await run(() => api(`/cases/${caseId}/decisions`, { body: {
      kind: f.get('kind'), outcome: f.get('outcome'), rationale: f.get('rationale'), amount,
      evidence_ids: f.getAll('evidence') } }), 'Decision recorded.')
  }
  return (
    <div className="cols-2">
      <Panel title="Record a decision">
        <div className="authority">
          <div><span>Your authority</span>
            <b>{user.authority_limit ? `£${user.authority_limit.toLocaleString()}` : user.role === 'siu' ? 'Fraud only' : 'None'}</b></div>
          <p>Coverage, liability, settlement and fraud decisions are made by people. ClaimLens records them; it never makes them.</p>
        </div>
        {readOnly ? <Empty>Read-only view.</Empty> : (
          <form className="form" onSubmit={submit}>
            <label>Decision<select name="kind"><option value="liability">Liability</option><option value="coverage">Coverage</option>
              <option value="settlement">Settlement</option><option value="fraud">Fraud (SIU only)</option></select></label>
            <label>Outcome<input name="outcome" required placeholder="e.g. accept 100% liability" /></label>
            <label>Amount (£, required for a settlement)<input name="amount" type="number" min={0} step="0.01" /></label>
            <label>Rationale<textarea name="rationale" rows={3} required /></label>
            <fieldset><legend>Evidence relied on</legend>
              {active.map((e) => <label key={e.evidence_id} className="check"><input type="checkbox" name="evidence" value={e.evidence_id} />{e.filename}</label>)}
            </fieldset>
            <button className="primary" type="submit">Record decision</button>
          </form>)}
      </Panel>
      <Panel title="Decisions on this case">
        {st.decisions.length === 0 ? <Empty>No decisions recorded.</Empty> : (
          <ul className="actions">{st.decisions.map((d) => {
            const flagged = st.review_required.filter((r) => r.decision_id === d.decision_id)
            return (
              <li key={d.decision_id}>
                <div className="act-top"><b>{d.kind[0].toUpperCase() + d.kind.slice(1)}: {d.outcome}</b><EpiBadge type="HUMAN_DECISION" /></div>
                <div className="small">{d.amount != null && <>£{d.amount.toLocaleString()} · </>}by {d.actor}</div>
                <div className="muted small">{d.rationale}</div>
                <div className="chips">{d.evidence_ids.map((e) => <span key={e} className="chip">{nameOf(e)}</span>)}</div>
                {flagged.length > 0 && <p className="banner warn small">Needs review: relied-on evidence changed since this decision.</p>}
              </li>)
          })}</ul>)}
      </Panel>
    </div>
  )
}

type AgentTrace = { agent: string; summary: string; ms: number }
type PolicyClause = { topic: string; evidence_id: string; filename: string; clause: string; page?: number; text: string; score: number }
type SearchHit = { source: string; evidence_id?: string; filename?: string; claim_id?: string; title?: string; outcome?: string;
  locator?: { page?: number; clause?: string }; text: string; score: number; matched?: string[] }

function PolicyAgentsTab({ caseId, nameOf }: { caseId: string; nameOf: (id: string) => string }) {
  const [trace, setTrace] = useState<AgentTrace[]>([])
  const [clauses, setClauses] = useState<PolicyClause[]>([])
  const [similar, setSimilar] = useState<SearchHit[]>([])
  const [query, setQuery] = useState('pre-existing damage exclusion')
  const [scope, setScope] = useState<'case' | 'policy' | 'history' | 'knowledge'>('policy')
  const [hits, setHits] = useState<SearchHit[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  useEffect(() => {
    Promise.all([
      api<{ trace: AgentTrace[] }>(`/cases/${caseId}/agent-run`),
      api<{ policy_clauses: PolicyClause[] }>(`/cases/${caseId}/policy-clauses`),
      api<SearchHit[]>(`/cases/${caseId}/similar-claims`),
    ]).then(([ag, pc, sim]) => {
      setTrace(ag.trace || [])
      setClauses(pc.policy_clauses || [])
      setSimilar(sim || [])
    }).catch((e) => setErr(e.message))
  }, [caseId])

  async function doSearch(e: FormEvent) {
    e.preventDefault()
    if (query.trim().length < 2) return
    setBusy(true); setErr('')
    try {
      const r = await api<{ hits: SearchHit[] }>(`/cases/${caseId}/search`, { body: { query: query.trim(), scope } })
      setHits(r.hits)
    } catch (ex: any) { setErr(ex.message) } finally { setBusy(false) }
  }

  return (
    <div className="stack">
      <Panel title="Rule checks (LangGraph pipeline, latest run)" className="module-dark">
        {trace.length === 0 ? <Empty>No agent run recorded yet.</Empty> : (
          <ol className="agent-flow">
            {trace.map((t, i) => (
              <li key={t.agent}>
                <span className="agent-num">{i + 1}</span>
                <div className="agent-body">
                  <div className="act-top"><b>{t.agent.replace(/_/g, ' ')}</b><span className="muted small mono">{t.ms} ms</span></div>
                  <div className="small muted">{t.summary}</div>
                </div>
              </li>
            ))}
          </ol>
        )}
        <p className="muted small">These steps are fixed rules with no AI model, so the same evidence always gives the same result. They record <EpiBadge type="AI_INFERENCE" /> findings and cannot approve or decide.</p>
      </Panel>

      <div className="cols-2">
        <Panel title="Retrieved policy clauses" className="module-green">
          {clauses.length === 0 ? <Empty>No policy clauses retrieved yet. Load a policy wording PDF or add late evidence.</Empty> : (
            <div className="stack-sm">
              {clauses.map((c, i) => (
                <div key={i} className="clause-card">
                  <div className="clause-ref">Clause {c.clause} · {c.filename}{c.page ? ` (p. ${c.page})` : ''} · {c.topic.replace(/_/g, ' ')}</div>
                  <p className="small">{c.text}</p>
                </div>
              ))}
            </div>
          )}
        </Panel>
        <Panel title="Hybrid RAG search (vector + BM25)">
          <form className="search-bar" onSubmit={doSearch}>
            <select value={scope} onChange={(e) => setScope(e.target.value as 'case' | 'policy' | 'history' | 'knowledge')}>
              <option value="policy">Policy wording</option>
              <option value="case">Current case files</option>
              <option value="history">Similar past claims</option>
              <option value="knowledge">Knowledge base</option>
            </select>
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search clauses, evidence, or past claims…" />
            <button className="primary" type="submit" disabled={busy}>{busy ? 'Searching…' : 'Search'}</button>
          </form>
          {err && <p className="error small">{err}</p>}
          {hits !== null && (hits.length === 0 ? <Empty>No matching passages found.</Empty> : (
            <div className="stack-sm" style={{ marginTop: 12 }}>
              {hits.map((h, i) => (
                <div key={i} className="hit-card">
                  <div className="act-top">
                    <b>{h.filename || `${h.claim_id} · ${h.title}`}{h.locator?.clause ? ` · Clause ${h.locator.clause}` : ''}{h.locator?.page ? ` (p. ${h.locator.page})` : ''}</b>
                    <span className="score">{h.score}</span>
                  </div>
                  <p className="small" style={{ margin: '4px 0' }}>{h.text}</p>
                  <div className="chips">
                    {h.evidence_id && <span className="chip">{nameOf(h.evidence_id)}</span>}
                    {h.outcome && <span className="chip">Outcome: {h.outcome}</span>}
                    {(h.matched || []).map((m) => <Pill key={m} tone="info">{m}</Pill>)}
                  </div>
                </div>
              ))}
            </div>
          ))}
        </Panel>
      </div>

      <Panel title="Similar past claims (context only)">
        {similar.length === 0 ? <Empty>No similar historical claims indexed yet.</Empty> : (
          <div className="stack-sm">
            {similar.map((s) => (
              <div key={s.claim_id} className="hit-card">
                <div className="act-top"><b>{s.claim_id} · {s.title}</b><Pill tone="muted">{s.outcome}</Pill></div>
                <p className="small muted" style={{ margin: '4px 0 0' }}>{s.text}</p>
              </div>
            ))}
          </div>
        )}
      </Panel>
    </div>
  )
}

function AuditTab({ events, caseId, onReplay }: { events: AuditEvent[]; caseId: string; onReplay: (seq: number) => void }) {
  const [filter, setFilter] = useState<Epistemic | ''>('')
  const [verify, setVerify] = useState<{ ok: boolean; events?: number; broken_at_seq?: number } | null>(null)
  const shown = useMemo(() => [...events].reverse().filter((e) => !filter || e.epistemic_type === filter), [events, filter])
  return (
    <Panel title="Audit trail" actions={<>
      {verify && <span className={verify.ok ? 'ok-text' : 'bad-text'}>{verify.ok ? `Chain intact (${verify.events} events)` : `Chain broken at event ${verify.broken_at_seq}`}</span>}
      <button onClick={() => api(`/cases/${caseId}/audit/verify`).then(setVerify)}>Verify hash chain</button></>}>
      <div className="filters">
        <button className={!filter ? 'on' : ''} onClick={() => setFilter('')}>All</button>
        {EPI_TYPES.map((t) => <button key={t} className={filter === t ? 'on' : ''} onClick={() => setFilter(t)}>{epiLabel(t)}</button>)}
      </div>
      <div className="table-scroll"><table className="table audit">
        <thead><tr><th>#</th><th>Recorded</th><th>Type</th><th>Event</th><th>By</th><th>Summary</th><th /></tr></thead>
        <tbody>{shown.map((e) => (
          <tr key={e.seq}>
            <td>{e.seq}</td><td className="nowrap">{fmtTime(e.recorded_at)}</td><td><EpiBadge type={e.epistemic_type} /></td>
            <td className="mono">{e.type}</td><td>{e.actor}</td><td className="small">{summarise(e)}</td>
            <td><button className="ghost" onClick={() => onReplay(e.seq)}>View as of here</button></td>
          </tr>))}</tbody>
      </table></div>
    </Panel>
  )
}

function summarise(e: AuditEvent): string {
  const p = e.payload
  switch (e.type) {
    case 'case.created': return `${p.claim_number}: ${p.description || p.loss_location}`
    case 'evidence.received': return `${p.filename} (${p.kind})${p.supersedes ? ' — correction' : ''}${p.duplicate_of ? ' — duplicate' : ''}`
    case 'evidence.checked': return p.read_problems.join('. ') || 'Read without problems'
    case 'evidence.confirmed': return Object.entries(p.corrections).map(([k, v]) => `${k} = ${fmtValue(v)}`).join(', ') || p.note || 'Confirmed as read'
    case 'fact.recorded': return `${p.field} = ${fmtValue(p.value)}${p.derivation?.kind === 'model' ? ` (${p.derivation.model})` : ''}`
    case 'inference.recorded': return `${p.field} = ${fmtValue(p.value)}`
    case 'issue.raised': return p.title
    case 'issue.resolved': return `Resolved ${p.key}`
    case 'action.proposed': return `${actionLabel(p.action_type)} · policy: ${p.policy.verdict}`
    case 'case.assigned': return p.owner ? `Given to ${p.owner}` : 'Back on the shared list'
    case 'decision.recorded': return `${p.kind}: ${p.outcome}`
    case 'agent.started': return p.goal
    case 'agent.step': return p.kind === 'tool' ? `${p.tool} ${p.args?.file || p.args?.query || ''}${p.why ? `: ${p.why}` : ''}`
      : `${p.verdicts.filter((v: any) => v.ok).length} of ${p.verdicts.length} findings passed${p.sent_back ? ', sent back' : ''}`
    case 'agent.finished': return p.error || `${p.findings.length} findings kept, ${p.withheld} withheld`
    case 'chat.asked': return p.question
    case 'chat.answered': return p.answer
    default: return p.reason || p.error || p.external_ref || p.note || ''
  }
}
