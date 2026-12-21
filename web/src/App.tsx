import { useEffect, useState } from 'react'
import { api, parseUser, setToken, currentToken, type User } from './api'
import { CaseView } from './CaseView'
import { CasesPage, ApprovalsPage, OpsPage } from './pages'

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
      <aside className="side">
        <div className="brand"><span className="lens" aria-hidden />ClaimLens</div>
        <nav>
          <button className={route.page === 'cases' || route.page === 'case' ? 'on' : ''} onClick={nav('/')}>Cases</button>
          <button className={route.page === 'approvals' ? 'on' : ''} onClick={nav('/approvals')}>Approvals</button>
          <button className={route.page === 'ops' ? 'on' : ''} onClick={nav('/ops')}>Operations</button>
        </nav>
        <div className="who">
          <div className="who-name">{user.name}</div>
          <div className="who-role">{user.role.replace('_', ' ')}</div>
          <div className="quick-switch" aria-label="Quick switch demo user">
            {DEMO_USERS.map((u) => (
              <button key={u.id} className={`chip-btn ${user.id === u.id ? 'on' : ''}`}
                title={`${u.name} — ${u.role}`} onClick={() => signIn(u.id).catch(() => {})}>
                {u.name}
              </button>
            ))}
          </div>
          <button className="link" onClick={() => { setToken(''); setUser(null) }}>Sign out</button>
        </div>
        <p className="side-note">AI informs. Humans decide coverage, liability, settlement and fraud.</p>
      </aside>
      <main className="main">
        {route.page === 'cases' && <CasesPage user={user} />}
        {route.page === 'case' && <CaseView key={route.id} caseId={route.id} user={user} />}
        {route.page === 'approvals' && <ApprovalsPage user={user} />}
        {route.page === 'ops' && <OpsPage user={user} />}
      </main>
    </div>
  )
}

function Login({ onPick }: { onPick: (id: string) => Promise<void> }) {
  const [err, setErr] = useState('')
  return (
    <div className="login">
      <div className="login-card">
        <div className="brand big"><span className="lens" aria-hidden />ClaimLens</div>
        <p className="lede">Multimodal claims investigation. Pick a demo user to sign in.</p>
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
        <p className="fine">Demo sign-in only. Synthetic data; no real claims.</p>
      </div>
    </div>
  )
}
