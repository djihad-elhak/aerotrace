import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowUp, Square } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { KeyboardEvent, ReactNode } from 'react'
import { useNavigate } from 'react-router'
import { Dawn, PlanView } from '../aircraft'
import type { Lit } from '../aircraft'
import { api } from '../api'
import { FlightPlan } from '../flightplan'
import type { Leg } from '../flightplan'
import { keyOf, stream, takeOver } from '../stream'
import type { About, Answer, Claim, Others, Searched } from '../stream'
import { Button, Choice, Page, plural, Problem, seconds, Source, useWorkspace } from '../ui'
import { useDocuments } from './documents'

export const EXAMPLES: [string, string][] = [
  ['What bird strike must the empennage of a transport airplane withstand?', 'A direct question'],
  ['How long must the emergency lights of a transport airplane keep working?', 'A number to find'],
  ['How often must the cabin crew of an A320 be retrained?', 'Not in these rules'],
]
type Scope = 'rules' | 'documents' | 'both'
type Exchange = { id: number; question: string; compare: boolean; understood?: string; limit?: string; searched?: Searched; writing?: string; checked?: { kept: number; removed: number }; answer?: Answer; comparing?: boolean; others?: Others; error?: Error; done?: boolean }

export function useAbout() {
  const w = useWorkspace()
  return useQuery({ queryKey: [w.id, 'assistant'], queryFn: () => api<About>(w.api + '/assistant') })
}
export function Privacy({ about, documents }: { about?: About; documents?: boolean }) {
  if (!about?.available) return null
  if (about.offline && about.model) return <p className="note">Offline: the model {about.model} runs inside this network. Nothing you type leaves it.</p>
  if (documents && about.model && !about.private_to_model) return <p className="note">The model is outside this network, so your documents and this question are not sent to it. You get the closest passage.</p>
  return <p className="note">{about.model ? about.sent_to.length ? `Questions go to ${about.sent_to.join(', ')} (${about.model}). Do not type anything confidential.` : `The model ${about.model} runs on this server. Questions stay here.` : 'No language model is connected, so you get the closest official passage and no written answer.'}</p>
}

export function AskPage() {
  const w = useWorkspace(), about = useAbout(), qc = useQueryClient(), go = useNavigate()
  const [list, setList] = useState<Exchange[]>([]), [draft, setDraft] = useState(''), [compare, setCompare] = useState(false), [chosen, choose] = useState<number | null>(null), [point, setPoint] = useState<string | null>(null), [scope, setScope] = useState<Scope>('rules')
  const docs = useDocuments().data?.documents, some = !!docs?.length, within: Scope = some ? scope : 'rules'
  const running = useRef<AbortController | null>(null)
  const busy = list.some((x) => !x.done), shown = list.find((x) => x.id === chosen) ?? list.at(-1)

  async function ask(text: string) {
    const question = text.trim()
    if (question.length < 3 || running.current) return
    const id = Date.now(), stop = (running.current = new AbortController())
    const change = (x: Partial<Exchange>) => setList((l) => l.map((e) => (e.id === id ? { ...e, ...x } : e)))
    const history = list.filter((x) => x.answer?.status === 'answered').slice(-2).map((x) => ({ question: x.understood ?? x.question, answer: x.answer!.text.slice(0, 2900) }))
    setList((l) => [...l, { id, question, compare }]); setDraft(''); choose(null); setPoint(null)
    try {
      await stream(w.api + '/assistant/ask', { question, history, compare, scope: within }, (event, data: never) => {
        const d = data as Record<string, unknown>
        if (event === 'understood') change({ understood: d.question as string })
        else if (event === 'writing') change({ writing: d.model as string })
        else if (event === 'comparing') change({ comparing: true })
        else change({ [event]: data })
      }, stop.signal)
      change({ done: true })
    } catch (error) { change({ error: error as Error, done: true }) }
    if (running.current === stop) running.current = null
    qc.invalidateQueries({ queryKey: [w.id, 'assistant'] })
  }
  const latest = useRef(ask); latest.current = ask
  useEffect(() => { const f = () => { if (!running.current) { const q = takeOver(); if (q) latest.current(q) } }; f(); addEventListener('aerotrace:ask', f); return () => removeEventListener('aerotrace:ask', f) }, [])
  useEffect(() => () => { running.current?.abort(); running.current = null }, [])
  useEffect(() => { if (list.length > 1) document.getElementById(`q${list.at(-1)!.id}`)?.scrollIntoView({ block: 'start' }) }, [list.length])
  const key = (e: KeyboardEvent) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); if (!busy) ask(draft) } }
  const halt = () => { running.current?.abort(); running.current = null; setList((l) => l.map((e) => (e.done ? e : { ...e, done: true, error: new Error('Stopped.') }))) }
  const off = about.data && !about.data.available

  const lit = useMemo<Lit>(() => {
    const a = shown?.answer
    return { found: shown?.searched?.passages.filter((p) => !p.document).map((p) => p.citation), kept: a?.claims.filter((c) => !c.document).map((c) => c.citation!), active: point && !shown?.searched?.passages.some((p) => p.document && keyOf(p) === point) ? [point] : [] }
  }, [shown?.searched, shown?.answer, point])

  const composer = (
    <form className="composer" onSubmit={(e) => { e.preventDefault(); ask(draft) }}>
      <label className="sr" htmlFor="question">Your question</label>
      <div className="console">
        <textarea id="question" rows={list.length ? 1 : 2} maxLength={500} value={draft} disabled={off} onChange={(e) => setDraft(e.target.value)} onKeyDown={key} placeholder={list.length ? 'Ask a follow-up question' : within === 'documents' ? 'Ask about your documents' : 'Ask about parts 21 to 49 of the US aviation rules'} />
        {busy ? <button type="button" className="send stop" aria-label="Stop" onClick={halt}><Square size={18} /></button> : <button type="submit" className="send" aria-label="Ask" disabled={off || draft.trim().length < 3}><ArrowUp size={22} /></button>}
      </div>
      {some && <Choice<Scope> label="Where to search" value={within} onChange={setScope} options={[['rules', 'Regulations'], ['documents', plural(docs!.length, 'document')], ['both', 'Both']]} />}
      <label className="tick"><input type="checkbox" role="switch" checked={compare} disabled={!about.data?.model} onChange={(e) => setCompare(e.target.checked)} />Also show what the model says without the checks</label>
      <Privacy about={about.data} documents={within !== 'rules'} />
    </form>
  )
  if (!list.length) return (
    <div className="launch">
      <Dawn />
      <div className="launch-body">
        <Page title="What do the rules say?" lead="The answer is built sentence by sentence from the official text. A sentence that does not match its source is deleted, and you see it.">
          {off ? <p className="caution">The assistant is not installed on this server. The regulations and the experiments work without it.</p> : <>
            {composer}
            <ul className="examples">{EXAMPLES.map(([q, why]) => <li key={q}><button type="button" onClick={() => ask(q)}><b>{q}</b><span>{why}</span></button></li>)}</ul>
          </>}
        </Page>
      </div>
    </div>
  )
  return (
    <div className="desk">
      <div className="talk"><h1 className="sr">Ask the regulations</h1>
        {list.map((x) => <OneExchange key={x.id} x={x} current={x === shown} several={list.length > 1} onShow={() => { choose(x.id); setPoint(null) }} onPoint={(c) => { if (x === shown) setPoint(c) }} />)}
        {composer}
      </div>
      <aside className="scope" aria-label="Evidence">
        {!(shown?.searched?.private && shown.searched.private === shown.searched.searched) && <PlanView lit={lit} links onOpen={(id) => go(`${w.url}/regulations/${id}`)} />}
        {shown?.searched ? <Sources s={shown.searched} a={shown.answer} point={point} onPoint={setPoint} /> : <p className="muted">The passages appear here as soon as they are found.</p>}
      </aside>
    </div>
  )
}

function legs(x: Exchange): Leg[] {
  const s = x.searched, a = x.answer, stopped = !!x.error, written = a ? a.claims.length + a.rejected.length : 0
  const leg = (label: string, done: boolean, now: boolean, detail?: string): Leg => ({ label, state: done ? 'done' : now && !stopped ? 'now' : stopped ? 'off' : 'next', detail })
  const out = [leg('Search', !!s, !s, s && `${s.passages.length} of ${s.searched.toLocaleString('en')} passages`)]
  if (a && !a.model) out.push({ label: 'Write', state: 'off', detail: a.model_unavailable ? 'Model not available' : 'No model connected' })
  else out.push(leg('Write', !!x.checked || !!a, !!s && !x.checked, a ? plural(written, 'sentence') : undefined), leg('Check', !!a, !!x.checked && !a, a ? `${a.claims.length} kept, ${a.rejected.length} deleted` : undefined))
  return out
}

function OneExchange({ x, current, several, onShow, onPoint }: { x: Exchange; current: boolean; several: boolean; onShow: () => void; onPoint: (c: string | null) => void }) {
  const s = x.searched, a = x.answer
  return (
    <section className="exchange" id={`q${x.id}`} aria-labelledby={`h${x.id}`}>
      <h2 id={`h${x.id}`}>{x.question}</h2>
      {x.understood && <p className="note">Understood as: {x.understood}</p>}
      <div aria-live="polite">
        <FlightPlan legs={legs(x)} />
        {a && <Result a={a} onPoint={onPoint} />}
        {x.limit && <p className="caution">{x.limit}</p>}
        <Problem error={x.error} />
      </div>
      {x.compare && a && (x.others || x.comparing) && <Side others={x.others} a={a} />}
      {several && s && !current && <Button className="show-evidence" onClick={onShow}>Show the evidence</Button>}
      {s && <details className="how small-only"><summary>Evidence</summary><Sources s={s} a={a} /></details>}
    </section>
  )
}

function Result({ a, onPoint }: { a: Answer; onPoint: (c: string | null) => void }) {
  if (a.status === 'answered') return (
    <div className="answer-box"><h3 className="state ok">Checked against the source</h3>
      <ul className="claims checked">{a.claims.map((c, n) => <li key={n} onPointerEnter={() => onPoint(keyOf(c))} onPointerLeave={() => onPoint(null)} onFocus={() => onPoint(keyOf(c))} onBlur={() => onPoint(null)}><p>{c.text} <Source citation={c.citation!} document={c.document} /></p></li>)}</ul><Removed claims={a.rejected} /></div>
  )
  const q = a.sources[0]
  return (
    <div className="answer-box"><h3 className="state none">No checked answer</h3>
      <p>{a.status === 'refused' ? 'Nothing relevant enough was found.' : a.model_unavailable ? 'The language model does not answer right now.' : !a.model ? 'No language model wrote an answer.' : a.rejected.length ? 'No sentence of the model passed the checks.' : 'The model found no answer in the passages.'}{q && ' This is the closest passage. It may not answer the question.'}</p>
      {q && <blockquote className="official"><Source citation={q.citation} document={q.document} /> {q.text}</blockquote>}
      <Removed claims={a.rejected} />
    </div>
  )
}

export const Removed = ({ claims }: { claims: Claim[] }) => claims.length > 0 && (
  <div className="removed-box"><h3 className="state stop">{plural(claims.length, 'sentence')} deleted</h3>
    <ul className="claims removed">{claims.map((c, n) => <li key={n}><p>{c.text}</p><span>{c.reason}</span></li>)}</ul></div>
)

function Side({ others, a }: { others?: Others; a: Answer }) {
  const cell = (t: string | null | undefined): ReactNode => (t === undefined ? <span className="working">Writing</span> : t === null ? <span className="muted">The model did not answer.</span> : t)
  return (
    <div className="side"><h3>The same model, three ways</h3>
      <dl>
        <div><dt>LLM alone</dt><dd>{cell(others?.closed_book)}</dd><dd className="muted">From memory, with no source</dd></div>
        <div><dt>Plain RAG</dt><dd>{cell(others?.naive_rag)}</dd><dd className="muted">Same passages, nothing checked</dd></div>
        <div><dt>AeroTrace</dt><dd>{a.claims.length ? a.claims.map((c) => c.text).join(' ') : 'No checked answer.'}</dd><dd className="muted">{plural(a.claims.length, 'sentence')} kept, {a.rejected.length} deleted</dd></div>
      </dl>
    </div>
  )
}

function Sources({ s, a, point, onPoint }: { s: Searched; a?: Answer; point?: string | null; onPoint?: (c: string | null) => void }) {
  const used = new Set(a?.claims.map(keyOf)), top = Math.max(...s.passages.map((p) => p.score), 1), rank = (n: number | null) => n ?? 'over 50', t = a?.timings
  return <>
    <h2>Evidence</h2>
    <p className="note">{s.private && s.private === s.searched ? 'Only documents that you may read were searched.' : s.parts.length ? `Part ${s.parts.join(' and ')}, chosen from the aircraft type in the question.` : 'All parts were searched.'}{s.private && s.private < s.searched ? ' Documents that you may read were searched too.' : ''} A score of {s.needed.toFixed(2)} or more counts as relevant.</p>
    <ol className="sources">{s.passages.map((p) => (
      <li key={p.citation + p.text.slice(0, 24)} className={`${used.has(keyOf(p)) ? 'used' : ''} ${keyOf(p) === point ? 'point' : ''}`} onPointerEnter={() => onPoint?.(keyOf(p))} onPointerLeave={() => onPoint?.(null)}>
        <details><summary><span><b>{p.citation}</b> {p.document && <br />}{p.title}</span><span className="score">{p.score.toFixed(2)}</span><meter min={0} max={top} value={Math.max(0, p.score)} aria-label={`Relevance ${p.score.toFixed(2)}`} /></summary>
          <blockquote>{p.text}</blockquote>
          <p className="note">By words: {rank(p.words)}. By meaning: {rank(p.meaning)}. Combined: {rank(p.fused)}. <Source citation={p.citation} document={p.document} /></p></details>
        {used.has(keyOf(p)) && <span className="state ok">Used in the answer</span>}
      </li>))}</ol>
    {t?.retrieval_s !== undefined && <p className="note">Search {seconds(1000 * t.retrieval_s)}{t.generation_s ? `, writing ${seconds(1000 * t.generation_s)}` : ''}.</p>}
  </>
}
