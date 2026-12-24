// Thin client for the ClaimLens API. The token is kept in sessionStorage for the demo.

export type User = { id: string; name: string; role: string; kind: string; authority_limit: number }
export type Epistemic = 'RECORDED_FACT' | 'AI_INFERENCE' | 'USER_INPUT' | 'AUTOMATED_ACTION' | 'HUMAN_DECISION'

export type Evidence = {
  evidence_id: string; kind: string; filename: string; sha256: string; size: number; status: string
  supersedes?: string | null; superseded_by?: string; duplicate_of?: string | null; recorded_at: string
  source?: { system: string; ref: string | null }
  read_problems?: string[]; unreadable?: boolean; can_retry?: boolean; missing?: string[]
  confirmed_by?: string; confirm_note?: string | null
}
export type Fact = {
  evidence_id: string; field: string; value: unknown; status: string; epistemic_type: Epistemic
  quote?: string | null; locator?: Record<string, unknown>; derivation?: Record<string, unknown>; unconfirmed?: boolean
}
export type Issue = {
  key: string; type: string; severity: 'high' | 'medium' | 'low'; title: string; evidence: string[]
  status: 'open' | 'resolved'; resolved_reason?: string; detail: Record<string, unknown>
}
export type Action = {
  action_id: string; action_type: string; params: Record<string, unknown>; status: string; semantic_key: string
  proposed_by: string; policy: { verdict: string; reason: string; tier?: number }; history: string[]
  external_ref?: string; error?: string; approved_by?: string; resumed_by?: string; case_id?: string; claim_number?: string
  message?: Message; sent?: { channel: 'email' | 'other' | 'simulated'; to?: string; meant_for?: string }; maybe_sent?: boolean
}
export type Message = { channel: 'email' | 'other'; to?: string | null; subject?: string; body?: string; note?: string | null }
export type Draft = Message & {
  subject: string; body: string; party: string; why?: string | null; mode: 'live' | 'test' | 'simulated'; test_to: string | null
  error?: string | null; maybe_sent?: boolean
}
export type Decision = {
  decision_id: string; kind: string; outcome: string; amount: number | null; rationale: string
  evidence_ids: string[]; actor: string
}
export type Assessment = { hypothesis: string; effect: 'supports' | 'weakens'; evidence_id: string; reason: string; weight: number }
export type HypothesisChange = {
  from_level: string | null; to_level: string; added: string[]; removed: string[]; trigger: string; seq: number; recorded_at: string
}
export type Hypothesis = {
  id: string; title: string; statement: string; level: string; supports: number; weakens: number
  assessments: Assessment[]; open_questions: string[]; history: HypothesisChange[]
  review?: { status: string; reason: string; actor: string } | null
  awaiting?: { action_id: string; action_type: string; params: Record<string, unknown>; status: string }[]
}
export type Inference = {
  evidence_id: string; field: string; value: unknown; view?: string; damage?: { part: string; note: string }[]; derivation?: Record<string, unknown>
}
export type CaseState = {
  inferences: Inference[]
  case: Record<string, any>; hypotheses: Record<string, Hypothesis>; evidence: Record<string, Evidence>; facts: Fact[]; issues: Record<string, Issue>
  actions: Record<string, Action>; decisions: Decision[]; review_required: any[]; notes: any[]
  owner: string | null; contacts: Record<string, string>; checks_failed: boolean; as_of_seq: number; what_we_dont_know: { open_gaps: number; open_contradictions: number }
}
export type SummaryLine = { key: string; type: Epistemic; text: string; warn: string | null; sources: { evidence_id: string; filename: string }[] }
export type SummarySection = { title: string; lines: SummaryLine[] }
export type SummaryView = {
  opening: string; sections: SummarySection[]; signature: string; times_signed: number
  signed: null | { overview: string; assessment: string; sections: SummarySection[]; left_out: SummaryLine[]; signed_by: string; recorded_at: string
    out_of_date: boolean; added: string[]; removed: string[] }
}
export type QueueItem = {
  case_id: string; claim_number: string; claim_type: string; owner: string | null; owner_name: string | null; due: string | null
  status: 'todo' | 'waiting' | 'done'; urgency: 'now' | 'soon' | 'later'; why: string[]
  todos: { kind: string; text: string; yours: boolean; action_id?: string }[]; waits: { text: string; days: number }[]
}
export type QueueView = {
  scope: 'mine' | 'unassigned' | 'all'; scopes: Record<'mine' | 'unassigned' | 'all', number>; total: number; offset: number; overdue: number
  counts: Record<QueueItem['status'], number>; items: QueueItem[]
}
export type Ranked = {
  semantic_key: string; action_type: string; params: Record<string, unknown>; addresses: string[]
  score: number; explanation: string; tests_hypotheses?: string[]
}
export type AuditEvent = {
  seq: number; type: string; epistemic_type: Epistemic; payload: any; actor: string
  valid_time: string | null; recorded_at: string; hash: string
}
export type TimelineItem = {
  time: string; label: string; source: string; epistemic_type: Epistemic; status: string; conflict?: string
}

let token = sessionStorage.getItem('claimlens.token') || ''

export function setToken(t: string) {
  token = t
  if (t) sessionStorage.setItem('claimlens.token', t)
  else sessionStorage.removeItem('claimlens.token')
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) { super(message); this.status = status }
}

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; form?: FormData } = {}): Promise<T> {
  const headers: Record<string, string> = {}
  if (token) headers.Authorization = `Bearer ${token}`
  let body: BodyInit | undefined
  if (opts.form) body = opts.form
  else if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(opts.body)
  }
  const res = await fetch(path, { method: opts.method || (body ? 'POST' : 'GET'), headers, body })
  if (res.status === 401 && token) {  // the sign-in ran out, or the public demo started afresh
    setToken('')
    location.reload()
  }
  if (!res.ok) {
    let msg = res.statusText
    try { msg = (await res.json()).detail ?? msg } catch { /* not JSON */ }
    throw new ApiError(res.status, typeof msg === 'string' ? msg : JSON.stringify(msg))
  }
  const type = res.headers.get('content-type') || ''
  return (type.includes('json') ? res.json() : res.text()) as Promise<T>
}

export async function fileUrl(evidenceId: string): Promise<string> {
  const res = await fetch(`/evidence/${evidenceId}/file?preview=true`, { headers: { Authorization: `Bearer ${token}` } })
  if (!res.ok) throw new ApiError(res.status, 'could not load file')
  return URL.createObjectURL(await res.blob())
}

/** Save a file the API makes, under the name the API gives it. */
export async function download(path: string) {
  const res = await fetch(path, { headers: { Authorization: `Bearer ${token}` } })
  if (!res.ok) throw new ApiError(res.status, 'could not make the file')
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = /filename="([^"]+)"/.exec(res.headers.get('content-disposition') ?? '')?.[1] ?? 'summary.pdf'
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 10000)
}

export function parseUser(t: string): User | null {
  try {
    const c = JSON.parse(atob(t.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')))
    return { id: c.sub, name: c.name, role: c.role, kind: c.kind, authority_limit: c.authority_limit }
  } catch { return null }
}

export const currentToken = () => token

type Health = { ai?: string; public_demo?: boolean }
let asked: Promise<Health> | undefined
/** What this server is set up for. Asked once. */
export const health = () => asked ??= api<Health>('/health').catch((): Health => { asked = undefined; return {} })
