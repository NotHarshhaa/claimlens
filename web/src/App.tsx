import { useEffect, useState } from 'react'
import { api, health, parseUser, setToken, currentToken, type User } from './api'
import { CaseView } from './CaseView'
import { CasesPage, ApprovalsPage, OpsPage } from './pages'
import { CollisionPlan, LensMark } from './drawings'
import { EmailDialog } from './Mail'
import { ReasonDialog } from './ui'

const DEMO_USERS = [
  { id: 'ada', name: 'Ada', role: 'Claims handler', note: 'Investigates, requests evidence, approves tier 1, decides up to £10,000' },
  { id: 'sam', name: 'Sam', role: 'Senior adjuster', note: 'Approves tier 2, decides up to £50,000, runs failure drills' },
  { id: 'sia', name: 'Sia', role: 'SIU investigator', note: 'Reviews fraud indicators; the only role that can record a fraud decision' },
  { id: 'otto', name: 'Otto', role: 'Auditor', note: 'Read-only: replays any case to any point in time' },
]

type Route = { page: 'cases' } | { page: 'case'; id: string } | { page: 'approvals' } | { page: 'ops' }

function readRoute(): Route {
  const h = location.hash.replace(/^#\/?/, '')
  if (h.startsWith('case/')) return { page: 'case', id: h.slice(5) }
  if (h === 'approvals' || h === 'ops') return { page: h }
  return { page: 'cases' }
}

export default function App() {
  const [user, setUser] = useState<User | null>(() => parseUser(currentToken()))
  const [route, setRoute] = useState<Route>(readRoute)

  useEffect(() => {
    const on = () => setRoute(readRoute())
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])

  async function signIn(id: string) {
    const r = await api<{ access_token: string }>('/auth/token', { body: { user_id: id } })
    setToken(r.access_token)
    setUser(parseUser(r.access_token))
  }

  if (!user) return <Login onPick={signIn} />

  const nav = (to: string) => () => { location.hash = to }
  return (
    <div className="shell">
      <Strip />
      <header className="top">
        <div className="utility">
          <span className="util-note">{user.name}</span>
          <div className="quick-switch" role="group" aria-label="Switch user">
            {DEMO_USERS.map((u) => (
              <button key={u.id} className={user.id === u.id ? 'on' : ''} aria-pressed={user.id === u.id}
                title={`${u.name}: ${u.role}`} onClick={() => signIn(u.id).catch(() => {})}>
                {u.name}
              </button>
            ))}
          </div>
          <button className="link" onClick={() => { setToken(''); setUser(null) }}>Sign out</button>
        </div>
        <div className="primary-nav">
          <a className="brand" href="#/"><LensMark />ClaimLens</a>
          <nav aria-label="Main">
            <button className={route.page === 'cases' || route.page === 'case' ? 'on' : ''} onClick={nav('/')}>Cases</button>
            <button className={route.page === 'approvals' ? 'on' : ''} onClick={nav('/approvals')}>Approvals</button>
            <button className={route.page === 'ops' ? 'on' : ''} onClick={nav('/ops')}>Operations</button>
          </nav>
        </div>
      </header>
      <main className="main">
        {route.page === 'cases' && <CasesPage user={user} />}
        {route.page === 'case' && <CaseView key={route.id} caseId={route.id} user={user} />}
        {route.page === 'approvals' && <ApprovalsPage user={user} />}
        {route.page === 'ops' && <OpsPage user={user} />}
      </main>
      <Footer />
      <ReasonDialog />
      <EmailDialog />
    </div>
  )
}

function Strip() {
  const [h, setHealth] = useState<Awaited<ReturnType<typeof health>>>({})
  useEffect(() => { health().then(setHealth) }, [])
  return <p className="strip">{h.ai && <b>{h.ai === 'live' ? 'Live AI' : 'AI offline'}</b>}{h.public_demo
    ? 'Public demo with made-up claims. Only you can see yours, and they are cleared every day. Do not type real personal details.' : 'Privacy-safe sample data'}</p>
}

function Footer() {
  return (
    <footer className="foot">
      <p className="foot-line">AI informs. <em>Humans decide.</em></p>
      <p>Coverage, liability, settlement and fraud decisions always belong to a person.</p>
    </footer>
  )
}

function Login({ onPick }: { onPick: (id: string) => Promise<void> }) {
  const [err, setErr] = useState('')
  return (
    <div className="shell">
      <Strip />
      <main className="login">
        <div className="login-split">
          <section className="login-say">
            <div className="brand"><LensMark size={30} />ClaimLens</div>
            <div>
              <h1 className="display">Find where the evidence disagrees</h1>
              <p>Photos, documents, video and statements become one claim file. ClaimLens marks each contradiction, cites its source and suggests the next step.</p>
            </div>
          </section>
          <section className="login-show">
            <CollisionPlan />
            <div className="float-card">
              <span className="pill pill-look">Contradiction</span>
              <b>Two photos predate the crash</b>
              <span className="mono">1 Mar 10:12 / loss 3 Mar 18:40</span>
            </div>
          </section>
        </div>
        <h2 className="pick">Choose your role</h2>
        <div className="users">
          {DEMO_USERS.map((u) => (
            <button key={u.id} className="user-tile" onClick={() => onPick(u.id).catch((e) => setErr(e.message))}>
              <span className="user-name">{u.name}</span>
              <span className="user-role">{u.role}</span>
              <span className="user-note">{u.note}</span>
            </button>
          ))}
        </div>
        {err && <p className="error">Sign-in failed: {err}. Is the API running?</p>}
      </main>
      <Footer />
    </div>
  )
}
