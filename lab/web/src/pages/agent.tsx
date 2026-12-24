import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowUp, BookOpen, Columns2, Network, Search, Square } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { Dawn, PlanView } from '../aircraft'
import type { Lit } from '../aircraft'
import { api } from '../api'
import { download, stream } from '../stream'
import type { AgentReport, Affected, Step, Tool } from '../stream'
import { Block, Button, Cite, Confirm, day, Loading, Page, plural, Problem, useAction, useSession, useWorkspace } from '../ui'
import { Privacy, Removed, useAbout } from './ask'

const EXAMPLES = [
  'If § 25.1309(b) changes, what else must I check?',
  'Compare the bird strike rules for transport airplanes and transport rotorcraft.',
  'Compare § 25.853 with § 29.853 on compartment interiors.',
]
const TOOLS: Record<Tool, [typeof Search, (a: Record<string, string>) => string]> = {
  search: [Search, (a) => `Searched for “${a.query}”`], read: [BookOpen, (a) => `Opened ${a.citation}`],
  impact: [Network, (a) => `Listed what depends on ${a.citation}`], compare: [Columns2, (a) => `Put ${a.citation} and ${a.other} side by side`],
}

export function AgentPage() {
  const w = useWorkspace(), { me } = useSession(), about = useAbout(), qc = useQueryClient(), go = useNavigate()
  const [task, setTask] = useState(''), [asked, setAsked] = useState(''), [steps, setSteps] = useState<Step[]>([]), [state, setState] = useState<'idle' | 'working' | 'writing' | 'done'>('idle')
  const [report, setReport] = useState<AgentReport | null>(null), [error, setError] = useState<unknown>(null), running = useRef<AbortController | null>(null)
  const saved = useQuery({ queryKey: [w.id, 'reports'], queryFn: () => api<{ id: string; task: string; approved_by: string; approved_at: string }[]>(w.api + '/assistant/reports') })
  useEffect(() => () => { running.current?.abort(); running.current = null }, [])
  const busy = state === 'working' || state === 'writing', a = about.data, off = a && (!a.available || !a.model)

  async function run(text: string) {
    if (running.current || text.trim().length < 3) return
    const stop = (running.current = new AbortController())
    setAsked(text.trim()); setTask(''); setSteps([]); setReport(null); setError(null); setState('working')
    try {
      await stream(w.api + '/assistant/agent', { task: text }, (event, data: never) => {
        const d = data as Step & AgentReport
        if (event === 'step') setSteps((s) => [...s, d])
        else if (event === 'done') setSteps((s) => s.map((x) => (x.n === d.n ? { ...x, ...d } : x)))
        else if (event === 'writing') setState('writing')
        else if (event === 'report') setReport(d)
      }, stop.signal)
    } catch (e) { setError(e) }
    if (running.current === stop) { running.current = null; setState('done') }
    qc.invalidateQueries({ queryKey: [w.id, 'assistant'] })
  }
  const stop = () => { running.current?.abort(); running.current = null; setState('done'); setError(new Error('Stopped.')) }

  const lit = useMemo<Lit>(() => ({ found: steps.flatMap((x) => x.found ?? []), kept: report?.claims.map((c) => c.citation!), active: steps.filter((x) => x.ok === undefined).flatMap((x) => [x.args.citation, x.args.other]).filter(Boolean) }), [steps, report])
  const form = (
    <form className="composer" onSubmit={(e) => { e.preventDefault(); run(task) }}>
      <label className="sr" htmlFor="task">Task</label>
      <div className="console">
        <textarea id="task" rows={asked ? 1 : 2} maxLength={500} value={task} disabled={busy || off} onChange={(e) => setTask(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); run(task) } }} placeholder={asked ? 'Give another task' : 'Describe the task, and name the paragraph if you know it'} />
        {busy ? <button type="button" className="send stop" aria-label="Stop" onClick={stop}><Square size={18} /></button> : <button type="submit" className="send" aria-label="Start" disabled={off || task.trim().length < 3}><ArrowUp size={22} /></button>}
      </div>
      <Privacy about={a?.model ? a : undefined} />
    </form>
  )
  const approved = !!saved.data?.length && <Block title="Approved reports"><ul className="lines">{saved.data.map((r) => <li key={r.id}><Link to={`${w.url}/agent/${r.id}`}>{r.task}</Link><span className="muted">{r.approved_by}, {day(r.approved_at)}</span></li>)}</ul></Block>
  if (!asked) return (
    <div className="launch">
      <Dawn />
      <div className="launch-body">
        <Page title="Give the agent a task" lead="It plans its own route through the rules: it searches, opens paragraphs, compares them and follows citations. It can only read. Nothing is saved until a person approves it.">
          {off ? <p className="caution">{a.available ? 'The agent needs a language model, and none is connected to this server.' : 'The agent is not installed on this server.'}</p> : <>{form}
            <ul className="examples">{EXAMPLES.map((t) => <li key={t}><button type="button" onClick={() => run(t)}><b>{t}</b></button></li>)}</ul></>}
          {approved}
        </Page>
      </div>
    </div>
  )
  return (
    <div className="desk">
      <div className="talk"><h1 className="sr">Agent</h1>
        <section className="exchange"><h2>{asked}</h2>
          <div aria-live="polite"><Steps steps={steps} open={!report} now={busy ? (state === 'writing' ? 'Writing the report, then checking each sentence' : steps.at(-1)?.ok === undefined && steps.length ? '' : 'Choosing the next step') : ''} /><Problem error={error} /></div>
          {report && <><ReportBody r={report} /><Decide r={report} demo={me.demo} onGone={() => { setReport(null); setAsked(''); setSteps([]); setState('idle') }} /></>}
        </section>
        {form}{approved}
      </div>
      <aside className="scope" aria-label="Where the agent looked"><PlanView lit={lit} links onOpen={(id) => go(`${w.url}/regulations/${id}`)} />
        <h2>Where it looked</h2><p className="note">{lit.found!.length ? `${plural(new Set(lit.found).size, 'paragraph')} opened or found. Lines are citations between them.` : 'Each paragraph lights up when the agent reaches it.'}</p>
        <ul className="lines">{[...new Set(lit.found)].map((f) => <li key={f}><Cite>{f}</Cite></li>)}</ul></aside>
    </div>
  )
}

function Steps({ steps, open, now = '' }: { steps: Omit<Step, 'n'>[]; open: boolean; now?: string }) {
  if (!steps.length && !now) return null
  const list = <ol className="trail">{steps.map((s, n) => { const [Icon, say] = TOOLS[s.tool]; return (
    <li key={n} className={s.ok === false ? 'bad' : s.ok === undefined && open ? 'now' : 'done'}><i aria-hidden="true"><Icon size={16} /></i><div><p className="strong">{say(s.args)}</p>{s.why && <p className="muted">{s.why}</p>}
      {s.ok === false ? <p>{s.said || 'This did not work.'}</p> : s.found && <p>{s.found.length ? s.found.map((f, i) => <span key={f}>{i > 0 && ', '}<Cite>{f}</Cite></span>) : 'Nothing relevant found.'}</p>}</div></li>) })}{now && <li className="now"><i aria-hidden="true" /><div><p className="working">{now}</p></div></li>}</ol>
  return open ? list : <details className="how"><summary>{plural(steps.length, 'step')} taken</summary>{list}</details>
}

function Decide({ r, demo, onGone }: { r: AgentReport; demo: boolean; onGone: () => void }) {
  const w = useWorkspace(), go = useNavigate(), url = `${w.api}/assistant/reports/${r.id}`
  const approve = useAction(() => api(url + '/approve', 'POST'), { done: 'Report approved', then: () => go(`${w.url}/agent/${r.id}`) })
  const drop = useAction(() => api(url, 'DELETE'), { done: 'Report discarded', then: onGone })
  return (
    <div className="decide"><h3>Keep this report?</h3>
      <p className="note">{demo ? 'The public demo saves nothing. In a real workspace, a researcher approves a report before others can see it.' : w.can('researcher') ? 'Only you can see it now. An approved report is visible to the workspace, with your name on it. Otherwise it is deleted within a day.' : 'Only a researcher can approve a report. You can still download it.'}</p>
      <div className="actions">{!demo && w.can('researcher') && <><Button kind="main" busy={approve.isPending} onClick={() => approve.mutate()}>Approve and save</Button><Button busy={drop.isPending} onClick={() => drop.mutate()}>Discard</Button></>}<Button onClick={() => download('aerotrace-report.md', r.markdown)}>Download</Button></div>
      <Problem error={approve.error ?? drop.error} />
    </div>
  )
}

function ReportBody({ r }: { r: AgentReport }) {
  const rows = (title: string, list: Affected[]) => list.length > 0 && <><h4>{title}</h4><ul className="lines">{list.map((d) => <li key={d.citation}><Cite>{d.citation}</Cite><span>{d.title}{d.via && <span className="muted"> through {d.via}</span>}</span></li>)}</ul></>
  return (
    <div className="agent-report"><h2 className="sr">Report</h2>
      {r.note && <p className="strong">{r.note}</p>}
      {r.claims.length > 0 && <ul className="claims checked">{r.claims.map((c, n) => <li key={n}><p>{c.text} <Cite>{c.citation!}</Cite></p></li>)}</ul>}
      <Removed claims={r.removed} />
      {r.impacts.map((i) => <section key={i.changed}><h3>If {i.changed} changes</h3><p className="note">Read from the citations in the text, not written by the model.</p>
        {!i.direct.length && <p>No indexed requirement cites it.</p>}{rows('Cite it directly', i.direct)}{rows('Cite one of those', i.transitive)}
        {i.test_sheets.length > 0 && <><h4>Test sheets, invented for the demonstration</h4><ul className="lines">{i.test_sheets.map((t) => <li key={t.id}><b>{t.id}</b><span>{t.title}</span></li>)}</ul></>}</section>)}
      {r.comparisons.map((c) => <section key={c.a + c.b}><h3>{c.a} and {c.b}</h3>
        <div className="scroll"><table className="versus"><thead><tr><th><Cite>{c.a}</Cite> {c.title_a}</th><th><Cite>{c.b}</Cite> {c.title_b}</th></tr></thead><tbody><tr><td>{c.text_a}</td><td>{c.text_b}</td></tr>
          <tr className="numbers"><td>Numbers found only here: {c.only_a.join(', ') || 'none'}</td><td>Numbers found only here: {c.only_b.join(', ') || 'none'}</td></tr></tbody></table></div></section>)}
      {r.sources.length > 0 && <details className="how"><summary>Official text of {plural(r.sources.length, 'paragraph')}</summary>{r.sources.map((s) => <blockquote key={s.citation}><Cite>{s.citation}</Cite> {s.title}<br />{s.text}</blockquote>)}</details>}
      <p className="note">Written by {r.model} in {Math.round(r.seconds)} s. The checks compare words and numbers, not meaning. Read the source before you rely on a sentence.</p>
    </div>
  )
}

export function SavedReport() {
  const w = useWorkspace(), { id } = useParams(), go = useNavigate(), [ask, setAsk] = useState(false)
  const q = useQuery({ queryKey: [w.id, 'report', id], queryFn: () => api<AgentReport>(`${w.api}/assistant/reports/${id}`), retry: false })
  if (!q.data) return <Page title="Agent report" back={[`${w.url}/agent`, 'Agent']}><Loading of={q} /></Page>
  const r = q.data
  return (
    <Page title={r.task} back={[`${w.url}/agent`, 'Agent']} lead={r.approved_at ? `Approved by ${r.approved_by} on ${day(r.approved_at)}.` : 'A draft that nobody has approved.'}
      actions={<><Button onClick={() => download('aerotrace-report.md', r.markdown)}>Download</Button>{w.can('researcher') && <Button onClick={() => setAsk(true)}>Delete</Button>}</>}>
      <Steps steps={r.steps} open={false} /><ReportBody r={r} />
      {ask && <Confirm title="Delete this report?" action="Delete the report" onClose={() => setAsk(false)} onConfirm={() => api(`${w.api}/assistant/reports/${id}`, 'DELETE').then(() => go(`${w.url}/agent`))}>It is removed for everyone in the workspace. This cannot be undone.</Confirm>}
    </Page>
  )
}
