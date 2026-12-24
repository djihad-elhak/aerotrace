import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowUp } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'
import { Dawn, PlanView } from '../aircraft'
import type { Lit } from '../aircraft'
import { api } from '../api'
import type { Me, Metrics, Rate } from '../api'
import { Evidence } from '../charts'
import demo from '../demo.json'
import { FlightPlan } from '../flightplan'
import { Logo } from '../logo'
import { handOver } from '../stream'
import { Button, plural, Problem } from '../ui'
import { EXAMPLES } from './ask'

// --- one answer, exactly as recorded in the final test (question B021, Qwen3-8B) -----------------
const FOUND = ['25.1411', '25.1415']
const STAGES = [
  { label: 'Search', text: 'The question names a transport airplane, so only its rules are searched. Words and meaning are ranked separately, then the best passages are read closely.' },
  { label: 'Write', text: 'The language model writes short sentences. Each one must name the passage it comes from.' },
  { label: 'Check', text: 'Fixed rules, not a second AI, compare each sentence with its source: numbers, words, and whether it answers the question.' },
]
function Recorded() {
  const [at, set] = useState(2)
  const lit = useMemo<Lit>(() => (at < 2 ? { found: FOUND } : { kept: ['25.1411'], removed: ['25.1415'] }), [at])
  return (
    <div className="recorded">
      <ol className="stages">{STAGES.map((s, i) => <li key={s.label}><button type="button" aria-pressed={at === i} onClick={() => set(i)}><b>{s.label}</b><span>{s.text}</span></button></li>)}</ol>
      <div className="record" aria-live="polite">
        <FlightPlan legs={STAGES.map((s, i) => ({ label: s.label, state: i < at || at === 2 ? 'done' : i === at ? 'now' : 'next' }))} />
        <h3>Where must liferafts be stowed on a transport airplane?</h3>
        {at === 0 ? <ul className="lines"><li><b>§ 25.1411(d)</b><span>General (safety equipment)</span></li><li><b>§ 25.1415</b><span>Ditching equipment</span></li></ul> : <>
          <ul className={`claims ${at === 2 ? 'checked' : ''}`}><li><p>Liferafts must be stowed near exits through which the rafts can be launched during an unplanned ditching. <b className="cite">§ 25.1411(d)</b></p></li>
            {at === 1 && <li><p>There must be an approved survival type emergency locator transmitter for use in one life raft. <b className="cite">§ 25.1415</b></p></li>}</ul>
          {at === 2 && <div className="removed-box"><h4 className="state stop">1 sentence deleted</h4><ul className="claims removed"><li><p>There must be an approved survival type emergency locator transmitter for use in one life raft.</p><span>true, but does not answer the question</span></li></ul></div>}
        </>}
        <p className="note">A real answer from Qwen3-8B, recorded in the final test. Two of its passages are shown.</p>
      </div>
      <PlanView lit={lit} />
    </div>
  )
}

// --- the change-impact tool, with its precomputed output -----------------------------------------
type Letter = 'a' | 'b' | 'c'
const LETTERS: Letter[] = ['a', 'b', 'c']
function Impact() {
  const [at, set] = useState<Letter>('b'), i = demo.impact[at]
  const lit = useMemo<Lit>(() => ({ active: ['25.1309'], found: demo.impact[at].direct.map(([c]) => c) }), [at])
  return (
    <div className="try">
      <div className="law"><h3>§ 25.1309 Equipment, systems, and installations</h3><p className="muted">Extract. Choose the paragraph that changes.</p>
        {LETTERS.map((l) => <button type="button" key={l} className="para" aria-pressed={at === l} onClick={() => set(l)}>
          {demo.paragraphs.filter((p) => p.path[0] === l).map((p, n) => <span key={n} className={`in${p.path.length - 1}`}><b>({p.path.at(-1)})</b> {p.text}</span>)}
        </button>)}
      </div>
      <div className="touched"><PlanView links lit={lit} />
        <div aria-live="polite"><p className="count">{i.direct.length ? `${plural(i.direct.length, 'other paragraph')} cite § 25.1309(${at})` : `No other paragraph cites § 25.1309(${at})`}</p>
          {i.transitive > 0 && <p className="muted">{i.transitive} more depend on those.</p>}
          <ul className="lines">{i.direct.map(([c, t]) => <li key={c}><b>{c}</b><span>{t}</span></li>)}</ul></div>
      </div>
    </div>
  )
}

// --- the final test: 149 new questions, Qwen3-8B, 95% Wilson intervals ---------------------------
const rate = (k: number, n: number): Rate => {
  const z = 1.959964, p = k / n, d = 1 + (z * z) / n, c = (p + (z * z) / (2 * n)) / d, h = (z * Math.sqrt((p * (1 - p)) / n + (z * z) / (4 * n * n))) / d
  return { k, n, value: p, low: Math.max(0, c - h), high: Math.min(1, c + h) }
}
const measured = (correct: number, wrong: number): Metrics => ({ correct: rate(correct, 89), false_answers: rate(wrong, 60), wrong: null, missed: null, latency_ms: null })
const RUNS = [{ id: '1', system: 'naive_rag', metrics: measured(83, 5) }, { id: '2', system: 'aerotrace', label: 'AeroTrace, as tested', metrics: measured(83, 17) }, { id: '3', system: 'aerotrace-v2', label: 'AeroTrace, corrected', metrics: measured(80, 4) }]

export function Front({ onDone }: { onDone: (m: Me) => void }) {
  const isDemo = useQuery({ queryKey: ['health'], queryFn: () => api<{ demo: boolean }>('/health'), staleTime: Infinity, retry: false }).data?.demo
  const open = useMutation({ mutationFn: () => api<Me>('/auth/demo', 'POST'), onSuccess: onDone })
  const [q, setQ] = useState(''), start = (text: string) => { if (text.trim().length < 3) return; handOver(text); open.mutate() }
  useEffect(() => { document.title = 'AeroTrace: ask the rules that aircraft are built on' }, [])
  return (
    <div className="front">
      <header className="bar"><span className="brand"><Logo />AeroTrace</span>{isDemo ? <Button busy={open.isPending} onClick={() => open.mutate()}>Open the demo</Button> : <Link className="btn" to="/signin">Sign in</Link>}</header>
      <main>
        <section className="sky">
          <Dawn />
          <div className="inner">
            <h1>Every aircraft is built on rules. <span>Ask them.</span></h1>
            <p className="lead">AeroTrace answers from the official US airworthiness text, checks each sentence against its source, and shows you what it deleted.</p>
            <Problem error={open.error} />
            {isDemo ? <form className="composer" onSubmit={(e) => { e.preventDefault(); start(q) }}>
              <label className="sr" htmlFor="first">Your question</label>
              <div className="console"><input id="first" maxLength={500} value={q} onChange={(e) => setQ(e.target.value)} placeholder="How long must emergency lights keep working?" /><button type="submit" className="send" aria-label="Ask" disabled={open.isPending || q.trim().length < 3}><ArrowUp size={22} /></button></div>
              <ul className="starters">{EXAMPLES.map(([t]) => <li key={t}><button type="button" onClick={() => start(t)}>{t}</button></li>)}</ul>
            </form> : <Link className="btn main" to="/signin">Sign in to ask</Link>}
          </div>
        </section>
        <section><div className="inner">
          <h2>Follow one answer from question to proof</h2>
          <Recorded />
        </div></section>
        <section className="deep"><div className="inner">
          <h2>Change one paragraph and see what it touches</h2>
          <p className="lead">An agent uses this map for longer tasks. It searches, opens paragraphs, compares them and follows citations. A person approves the report.</p>
          <Impact />
        </div></section>
        <section><div className="inner results">
          <div><h2>The final test proved the first design wrong</h2>
            <p>149 new questions were frozen before the run. Plain RAG, told that it may refuse, gave 5 false answers out of 60. AeroTrace gave 17, with the same number of correct answers.</p>
            <p>There were two causes. AeroTrace showed the closest passage when no sentence passed its checks, and its model was never told that it may refuse. This site runs the corrected version.</p></div>
          <div><Evidence runs={RUNS} note={false} />
            <p className="note">Qwen3-8B, 89 answerable and 60 unanswerable questions, 95% intervals. The corrected version was scored afterwards on the same saved outputs, so it still needs a test on new questions. No aviation expert has reviewed the questions. The live site may use another model, with other results.</p></div>
        </div></section>
      </main>
      <footer><p>Regulation text: 14 CFR as amended to 24 July 2026, public domain, without appendices. This is a research tool, not a means of compliance. Always check the official source.</p><p>The aircraft pictures were generated with AI. They show no real airline or aircraft type.</p></footer>
    </div>
  )
}
