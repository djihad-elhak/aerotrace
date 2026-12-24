import { useQuery, useQueryClient } from '@tanstack/react-query'
import { BookOpen, FileText, FlaskConical, KeyRound, LogOut, MessageSquareText, Monitor, Moon, Route as RouteIcon, ScrollText, Search, Settings, Sun, Users } from 'lucide-react'
import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { Link, Navigate, NavLink, Outlet, Route, Routes, useLocation, useNavigate, useParams } from 'react-router'
import { api, ApiError, setSession, whenReopened, whenSignedOut } from './api'
import type { Me } from './api'
import { Account } from './pages/account'
import { AcceptInvite, SignIn } from './pages/auth'
import { Front } from './pages/front'
import { ExperimentPage, Experiments, NewExperiment } from './pages/experiments'
import { AgentPage, SavedReport } from './pages/agent'
import { AskPage } from './pages/ask'
import { DocumentPage, Documents } from './pages/documents'
import { Overview } from './pages/overview'
import { QuestionSetPage, QuestionSets } from './pages/questions'
import { BlindReview, RunPage } from './pages/runs'
import { Traceability } from './pages/trace'
import { Activity, Team, Tokens } from './pages/workspace'
import { Logo } from './logo'
import { handOver } from './stream'
import { currentTheme, setTheme } from './theme'
import type { Theme } from './theme'
import { Button, Dialog, Empty, Loading, Problem, Session, useSession, useWorkspace } from './ui'

const Compare = lazy(() => import('./pages/compare').then((m) => ({ default: m.Compare })))
const Regulations = lazy(() => import('./pages/regulations').then((m) => ({ default: m.Regulations })))
const Report = lazy(() => import('./pages/report').then((m) => ({ default: m.Report })))

/** Who is here. A link into the public demo opens it, without a stop at the front page. */
async function whoAmI(): Promise<Me> {
  const m = await api<Me>('/auth/me').catch(async (e) => {
    const inside = location.pathname.startsWith('/w/') && e instanceof ApiError && e.status === 401
    if (inside && (await api<{ demo: boolean }>('/health')).demo) return api<Me>('/auth/demo', 'POST')
    throw e
  })
  setSession(m)
  return m
}

export function App() {
  const qc = useQueryClient(), { pathname } = useLocation()
  const q = useQuery({ queryKey: ['me'], queryFn: whoAmI, staleTime: Infinity, retry: false })
  useEffect(() => whenSignedOut(() => { qc.clear(); qc.invalidateQueries({ queryKey: ['me'] }) }), [qc])
  useEffect(() => whenReopened((m) => qc.setQueryData(['me'], m)), [qc])
  const signedIn = (m: Me) => { setSession(m); qc.setQueryData(['me'], m) }

  if (pathname === '/invite') return <AcceptInvite onDone={signedIn} />
  if (q.isPending) return null
  if (q.error && !(q.error instanceof ApiError && q.error.status === 401)) {
    return <main className="lone"><Problem error={q.error} /><Button onClick={() => q.refetch()}>Try again</Button></main>
  }
  if (!q.data) return pathname === '/' ? <Front onDone={signedIn} /> : <SignIn onDone={signedIn} />
  const home = q.data.workspaces[0]
  return (
    <Session.Provider value={{ me: q.data, refresh: () => qc.invalidateQueries({ queryKey: ['me'] }) }}>
      <Routes>
        <Route path="/w/:ws" element={<Shell />}>
          <Route index element={<AskPage />} />
          <Route path="agent" element={<AgentPage />} />
          <Route path="agent/:id" element={<SavedReport />} />
          <Route path="research" element={<Overview />} />
          <Route path="experiments" element={<Experiments />} />
          <Route path="experiments/new" element={<NewExperiment />} />
          <Route path="experiments/:id" element={<ExperimentPage />} />
          <Route path="experiments/:id/report" element={<Report />} />
          <Route path="runs/:id" element={<RunPage />} />
          <Route path="runs/:id/review" element={<BlindReview />} />
          <Route path="compare" element={<Compare />} />
          <Route path="questions" element={<QuestionSets />} />
          <Route path="questions/:id" element={<QuestionSetPage />} />
          <Route path="regulations/:section?" element={<Regulations />} />
          <Route path="trace" element={<Traceability />} />
          <Route path="documents" element={<Documents />} />
          <Route path="documents/:id" element={<DocumentPage />} />
          <Route path="team" element={<Team />} />
          <Route path="tokens" element={<Tokens />} />
          <Route path="activity" element={<Activity />} />
          <Route path="account" element={q.data.demo ? <Missing /> : <Account />} />
          <Route path="*" element={<Missing />} />
        </Route>
        <Route path="*" element={home ? <Navigate to={`/w/${home.id}`} replace /> : <main className="lone"><Empty title="No workspace yet">Ask a workspace owner to invite you.</Empty></main>} />
      </Routes>
    </Session.Provider>
  )
}
const Missing = () => <Empty title="Page not found">The address may be mistyped, or the item was deleted.</Empty>

const RESEARCH = ['research', 'experiments', 'runs', 'compare', 'questions']
const MODES: [string, typeof BookOpen, string][] = [['', MessageSquareText, 'Ask'], ['/agent', RouteIcon, 'Agent'], ['/regulations', BookOpen, 'Regulations'], ['/documents', FileText, 'Documents'], ['/research', FlaskConical, 'Research']]

function Shell() {
  const { ws } = useParams(), { me } = useSession(), { pathname } = useLocation(), [jump, setJump] = useState(false)
  useEffect(() => { window.scrollTo(0, 0) }, [pathname])
  useEffect(() => {
    const f = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); setJump(true) } }
    addEventListener('keydown', f); return () => removeEventListener('keydown', f)
  }, [])
  if (!me.workspaces.some((w) => w.id === ws)) return <Navigate to="/" replace />
  const base = `/w/${ws}`, area = pathname.slice(base.length + 1).split('/')[0], research = RESEARCH.includes(area), papers = area === 'documents' || area === 'trace'
  return (
    <div className="shell">
      <a className="skip" href="#main">Skip to content</a>
      <header className="bar">
        <Link to={base} className="brand"><Logo />AeroTrace</Link>
        <nav className="modes" aria-label="Main">{MODES.map(([to, Icon, text]) => { const on = to === '/research' ? research : to === '/documents' ? papers : `/${area}` === (to || '/'); return <Link key={to} to={base + to} aria-current={on ? 'page' : undefined}><Icon size={18} aria-hidden="true" /><span>{text}</span></Link> })}</nav>
        <div className="bar-end"><button type="button" className="jump" aria-keyshortcuts="Control+K" onClick={() => setJump(true)}><Search size={17} aria-hidden="true" /><span>Go to</span><kbd aria-hidden="true">Ctrl K</kbd></button><Menu key={pathname} /></div>
      </header>
      {research && <nav className="tabs" aria-label="Research">{[['/research', 'Overview'], ['/experiments', 'Experiments'], ['/compare', 'Compare runs'], ['/questions', 'Question sets']].map(([to, t]) => <Link key={to} to={base + to} aria-current={`/${area === 'runs' ? 'experiments' : area}` === to ? 'page' : undefined}>{t}</Link>)}</nav>}
      {papers && <nav className="tabs" aria-label="Documents">{[['/documents', 'Files'], ['/trace', 'Traceability']].map(([to, t]) => <Link key={to} to={base + to} aria-current={`/${area}` === to ? 'page' : undefined}>{t}</Link>)}</nav>}
      <main id="main" tabIndex={-1}><Suspense fallback={<Loading of={{ isPending: true, error: null }} />}><Outlet key={ws} /></Suspense></main>
      {jump && <Jump onClose={() => setJump(false)} />}
    </div>
  )
}

function Menu() {
  const w = useWorkspace(), { me } = useSession(), go = useNavigate(), qc = useQueryClient(), box = useRef<HTMLDetailsElement>(null)
  useEffect(() => {
    const away = (e: PointerEvent) => { if (box.current?.open && !box.current.contains(e.target as Node)) box.current.open = false }
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape' && box.current?.open) { box.current.open = false; box.current.querySelector('summary')?.focus() } }
    addEventListener('pointerdown', away); addEventListener('keydown', esc); return () => { removeEventListener('pointerdown', away); removeEventListener('keydown', esc) }
  }, [])
  const item = (to: string, Icon: typeof BookOpen, text: string) => <NavLink to={w.url + to}><Icon size={17} aria-hidden="true" />{text}</NavLink>
  return (
    <details className="menu" ref={box}>
      <summary aria-label={`Menu of ${me.user.name}`}><span>{me.user.name.slice(0, 1).toUpperCase()}</span></summary>
      <div>
        <p className="strong">{me.user.name}</p>
        {me.workspaces.length > 1
          ? <select aria-label="Workspace" value={w.id} onChange={(e) => go(`/w/${e.target.value}`)}>{me.workspaces.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select>
          : <p className="muted">{w.name}</p>}
        <ThemeSwitch />
        {item('/team', Users, 'Team')}{w.can('researcher') && item('/tokens', KeyRound, 'API tokens')}{w.can('owner') && item('/activity', ScrollText, 'Activity log')}{!me.demo && item('/account', Settings, 'Account')}
        <button type="button" onClick={async () => { await api('/auth/logout', 'POST').catch(() => {}); qc.clear(); location.assign('/') }}><LogOut size={17} aria-hidden="true" />Sign out</button>
      </div>
    </details>
  )
}

/** One box to reach everything: a page, a paragraph of the rules, or a new question. */
function Jump({ onClose }: { onClose: () => void }) {
  const w = useWorkspace(), go = useNavigate(), [text, setText] = useState(''), [at, setAt] = useState(0), t = text.trim()
  const cite = t.match(/^§?\s*(\d+\.\d+[a-z]?)((?:\([^)]+\))*)$/)
  const to = (path: string) => () => go(w.url + path)
  const pages: [string, () => void][] = [['Ask', to('')], ['Agent', to('/agent')], ['Regulations', to('/regulations')], ['Documents', to('/documents')], ['Traceability', to('/trace')], ['Research overview', to('/research')], ['Experiments', to('/experiments')], ['Compare runs', to('/compare')], ['Question sets', to('/questions')], ['Team', to('/team')]]
  const items: [string, () => void][] = [
    ...(cite ? [[`Open § ${cite[1]}${cite[2]}`, to(`/regulations/${cite[1]}${cite[2] ? '?p=' + encodeURIComponent(cite[2]) : ''}`)] as [string, () => void]] : []),
    ...pages.filter(([n]) => n.toLowerCase().includes(t.toLowerCase())),
    ...(t.length > 2 && !cite ? [[`Ask: ${t}`, () => { go(w.url); handOver(t) }], [`Search the regulations: ${t}`, to(`/regulations?q=${encodeURIComponent(t)}`)]] as [string, () => void][] : []),
  ]
  const run = (i: number) => { const f = items[i]?.[1]; if (f) { onClose(); f() } }
  return (
    <Dialog title="Go to" onClose={onClose}>
      <div className="palette">
        <input autoFocus role="combobox" aria-expanded="true" aria-controls="jump-list" aria-activedescendant={items[at] ? `jump-${at}` : undefined} aria-label="Page, paragraph or question" placeholder="A page, a paragraph such as 25.1309(b), or a question" maxLength={500} value={text}
          onChange={(e) => { setText(e.target.value); setAt(0) }}
          onKeyDown={(e) => { if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); setAt((at + (e.key === 'ArrowDown' ? 1 : items.length - 1)) % (items.length || 1)) } else if (e.key === 'Enter') { e.preventDefault(); run(at) } }} />
        <ul id="jump-list" role="listbox" aria-label="Results">{items.map(([n], i) => <li key={n} id={`jump-${i}`} role="option" aria-selected={i === at} onPointerMove={() => setAt(i)} onClick={() => run(i)}>{n}</li>)}</ul>
      </div>
    </Dialog>
  )
}

export function ThemeSwitch() {
  const [t, set] = useState(currentTheme)
  const options: [Theme, typeof Sun, string][] = [['dark', Moon, 'Night'], ['light', Sun, 'Day'], ['auto', Monitor, 'Same as the device']]
  return <div className="theme" role="group" aria-label="Appearance">{options.map(([v, Icon, text]) => <button type="button" key={v} aria-pressed={t === v} aria-label={text} title={text} onClick={() => { setTheme(v); set(v) }}><Icon size={16} aria-hidden="true" /></button>)}</div>
}
