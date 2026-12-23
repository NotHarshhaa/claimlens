import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api } from './api'
import { LensMark } from './drawings'

type Citation = { n: number; kind: string; label: string; quote: string; locator?: { page?: number; clause?: string } }
type Answer = { answer: string; citations: Citation[]; grounded: boolean }
type Message = { role: 'user' | 'assistant'; text: string; citations?: Citation[]; failed?: boolean }

const STARTERS = [
  'Why is this claim flagged?', 'What evidence is missing or in conflict?',
  'Does the policy cover damage that existed before the crash?', 'What should I do next, and why?',
]

/** Answer text with its [1] markers shown as small source numbers. Plain text only: nothing is rendered as HTML. */
const withMarks = (text: string) => text.split(/(\[\d+\])/).map((part, i) =>
  /^\[\d+\]$/.test(part) ? <sup key={i}>{part.slice(1, -1)}</sup> : part)

export function Chat({ caseId, asOf, onAnswer }: { caseId: string; asOf?: string; onAnswer: () => void }) {
  const [open, setOpen] = useState(false)
  const [messages, setMessages] = useState<Message[]>([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const end = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => { if (open) input.current?.focus() }, [open])
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }) }, [messages, busy])

  async function ask(question: string) {
    const q = question.trim()
    if (q.length < 2 || busy) return
    const history = messages.filter((m) => !m.failed).slice(-6).map(({ role, text }) => ({ role, text }))
    setMessages((m) => [...m, { role: 'user', text: q }]); setText(''); setBusy(true)
    try {
      const at = asOf ? `?as_of=${encodeURIComponent(asOf)}` : ''
      const r = await api<Answer>(`/cases/${caseId}/chat${at}`, { body: { question: q, history } })
      setMessages((m) => [...m, { role: 'assistant', text: r.answer, citations: r.citations }])
      onAnswer()
    } catch (e: any) {
      setMessages((m) => [...m, { role: 'assistant', text: e.message, failed: true }])
    } finally { setBusy(false); input.current?.focus() }
  }

  if (!open) return <button className="chat-open" onClick={() => setOpen(true)}><i aria-hidden="true" />Ask this case</button>
  return (
    <section className="chat" role="dialog" aria-label="Ask this case" onKeyDown={(e) => { if (e.key === 'Escape') setOpen(false) }}>
      <header className="chat-head">
        <div><span className="brand"><LensMark />Ask this case</span>
          <p>{asOf ? 'Answers from the case as it was at this point.' : 'Answers from this case’s files and the knowledge base, with sources. It cannot decide or act.'}</p></div>
        <button className="on-dark" onClick={() => setOpen(false)}>Close</button>
      </header>
      <div className="chat-log" aria-live="polite">
        {messages.length === 0 && (
          <div className="chat-asks">
            {STARTERS.map((s) => <button key={s} onClick={() => ask(s)}>{s}</button>)}
          </div>)}
        {messages.map((m, i) => m.role === 'user' ? <p key={i} className="chat-q">{m.text}</p> : (
          <div key={i} className="chat-a">
            <p className={m.failed ? 'error' : ''}>{withMarks(m.text)}</p>
            {!!m.citations?.length && (
              <details className="chat-src">
                <summary>{m.citations.length} source{m.citations.length > 1 ? 's' : ''}</summary>
                <ul>{m.citations.map((c) => (
                  <li key={c.n}><b>{c.n}. {c.label}{c.locator?.clause ? `, clause ${c.locator.clause}` : ''}{c.locator?.page && c.label.endsWith('.pdf') ? `, page ${c.locator.page}` : ''}</b>
                    <q>{c.quote}</q></li>))}</ul>
              </details>)}
          </div>))}
        {busy && <p className="muted">Searching the case files…</p>}
        <div ref={end} />
      </div>
      <form onSubmit={(e: FormEvent) => { e.preventDefault(); ask(text) }}>
        <input ref={input} value={text} maxLength={500} onChange={(e) => setText(e.target.value)} aria-label="Your question" placeholder="Ask about this case" />
        <button className="primary" type="submit" disabled={busy || text.trim().length < 2}>Ask</button>
      </form>
    </section>
  )
}
