import { useQuery } from '@tanstack/react-query'
import { Check, X } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link } from 'react-router'
import { api } from '../api'
import { Block, Button, ButtonLink, Choice, Empty, Loading, Page, plural, Problem, Source, useAction, useSession, useWorkspace } from '../ui'

export type Kind = 'requirement' | 'test' | 'anomaly' | 'component'
export type State = 'verified' | 'failed' | 'anomaly' | 'untested' | 'unclear'
export type Item = { ref: string; kind: Kind; text: string; name: string; document: string; page: number; result: string | null }
export type TraceData = {
  items: Item[]; links: [string, string][]; rules: Record<string, string[]>; states: Record<string, State>
  confirmed: { test: string; requirement: string; by: string; at: string }[]
  gaps: { orphan_tests: string[]; no_component: string[]; missing: { item: string; identifier: string }[]; twice: { identifier: string; name: string; page: number }[]; unknown_rules: string[] }
}
export const STATES: Record<State, [string, string]> = { verified: ['Verified', 'ok'], failed: ['Test failed', 'stop'], anomaly: ['Open anomaly', 'none'], untested: ['Not tested', 'none'], unclear: ['Result not clear', 'none'] }
export function useTrace(enabled = true) {
  const w = useWorkspace()
  return useQuery({ queryKey: [w.id, 'trace'], queryFn: () => api<TraceData>(w.api + '/trace'), enabled })
}
export const StateMark = ({ s }: { s: State }) => <span className={`state ${STATES[s][1]}`}>{STATES[s][0]}</span>

const COLUMNS: [string, string][] = [['rule', 'Rules'], ['component', 'Components'], ['requirement', 'Requirements'], ['test', 'Tests'], ['anomaly', 'Anomalies']]
const WIDTH = 15, STEP = (100 - WIDTH) / 4, ROW = 52, MOST = 120
type Node = { id: string; col: number; y: number; label: string; tone: string }

/** Requirements keep the order of the document. Everything else sits as close as it can to what it is linked with. */
function layout(t: TraceData, shown: string[]) {
  const edges: [string, string][] = [...t.links.filter(([a, b]) => shown.includes(a) || shown.includes(b) || shown.some((r) => t.links.some(([x, y]) => (x === a || x === b) && y === r))), ...shown.flatMap((r) => (t.rules[r] ?? []).map((x): [string, string] => [r, '§' + x]))]
  const items = new Map(t.items.map((i) => [i.ref, i])), near = new Map<string, string[]>()
  for (const [a, b] of edges) { near.set(a, [...(near.get(a) ?? []), b]); near.set(b, [...(near.get(b) ?? []), a]) }
  const at = new Map<string, Node>()
  shown.forEach((id, n) => at.set(id, { id, col: 2, y: n, label: id, tone: STATES[t.states[id]][1] }))
  const place = (col: number, ids: string[]) => {
    const wish = ids.map((id) => { const ys = (near.get(id) ?? []).flatMap((x) => at.get(x)?.y ?? []); return { id, y: ys.length ? ys.reduce((a, b) => a + b, 0) / ys.length : 1e6 } }).sort((a, b) => a.y - b.y)
    // Components sit between two rows, so that the line of a rule never touches them
    const half = col === 1 ? .5 : 0
    let next = half
    for (const { id, y } of wish) { const i = items.get(id), want = y > 1e5 ? next : y, at_y = Math.max(next, half ? Math.floor(want) + half : want); next = at_y + 1; at.set(id, { id, col, y: at_y, label: id, tone: i?.kind === 'test' ? (i.result === 'passed' ? 'ok' : i.result === 'failed' ? 'stop' : 'none') : i?.kind === 'anomaly' ? (i.result === 'closed' ? 'ok' : 'stop') : '' }) }
  }
  const ends = [...near.keys()].filter((x) => !at.has(x))
  place(0, ends.filter((x) => x.startsWith('§')))
  place(1, ends.filter((x) => items.get(x)?.kind === 'component'))
  place(3, [...ends.filter((x) => items.get(x)?.kind === 'test')])
  place(4, [...ends.filter((x) => items.get(x)?.kind === 'anomaly')])
  return { at, edges: edges.filter(([a, b]) => at.has(a) && at.has(b)), near, height: Math.max(...[...at.values()].map((n) => n.y)) + 1 }
}
/** The chain of an item. It turns around only at the item itself, or one shared part would light up everything. */
function chain(id: string, near: Map<string, string[]>, at: Map<string, Node>) {
  const on = new Set([id])
  const walk = (x: string, side: number) => { for (const y of near.get(x) ?? []) { const d = (at.get(y)?.col ?? 0) - (at.get(x)?.col ?? 0); if (!on.has(y) && (side === 0 || d * side > 0 || (at.get(x)?.col === 2 && x !== id))) { on.add(y); walk(y, Math.sign(d)) } } }
  walk(id, 0)
  return on
}

export function Traceability() {
  const w = useWorkspace(), q = useTrace(), t = q.data, [only, setOnly] = useState<State | 'all'>('all'), [picked, pick] = useState<string | null>(null)
  const all = useMemo(() => t?.items.filter((i) => i.kind === 'requirement').map((i) => i.ref) ?? [], [t])
  const chosen = useMemo(() => all.filter((r) => only === 'all' || t!.states[r] === only), [all, only, t]), shown = chosen.slice(0, MOST)
  const map = useMemo(() => (t && shown.length ? layout(t, shown) : null), [t, shown])
  const lit = useMemo(() => (map && picked && map.at.has(picked) ? chain(picked, map.near, map.at) : null), [map, picked])
  if (!t) return <Page title="Traceability"><Loading of={q} /></Page>
  const lead = 'From the rule to the requirement, its test and its anomalies, read from the documents that you may open.'
  if (!all.length) return <Page title="Traceability" lead={lead}><Empty title="No requirement found" action={<ButtonLink to={w.url + '/documents'}>Open the documents</ButtonLink>}>Add a specification whose requirements start with an identifier, for example “SYS-BRK-002. The brake pressure shall reach 207 bar”.</Empty></Page>
  const count = (s: State) => all.filter((r) => t.states[r] === s).length
  const options: [State | 'all', string][] = [['all', `All ${all.length}`], ...(Object.keys(STATES) as State[]).filter(count).map((s): [State, string] => [s, `${STATES[s][0]} ${count(s)}`])]
  return (
    <Page title="Traceability" lead={lead}>
      <Choice label="Requirements to show" value={only} onChange={(v) => { setOnly(v); pick(null) }} options={options} />
      {chosen.length > MOST && <p className="caution">The first {MOST} of {chosen.length} requirements are shown. Choose a state to see fewer.</p>}
      {map && <div className="trace">
        <div className="scroll"><div className="web">
          <div className="heads" aria-hidden="true">{COLUMNS.map(([k, name]) => <span key={k}>{name}</span>)}</div>
          <div className={`plot ${lit ? 'dim' : ''}`} style={{ height: map.height * ROW }}>
            <svg viewBox={`0 0 100 ${map.height * ROW}`} preserveAspectRatio="none" aria-hidden="true">{map.edges.map(([a, b]) => { let p = map.at.get(a)!, n = map.at.get(b)!; if (p.col > n.col) [p, n] = [n, p]; const x = p.col * STEP + WIDTH, u = n.col * STEP, y = p.y * ROW + 21, v = n.y * ROW + 21, m = (x + u) / 2; const d = p.col === 0 ? `M${x} ${y}C${STEP - 2} ${y} ${STEP - 5} ${v} ${STEP - .4} ${v}H${u}` : `M${x} ${y}C${m} ${y} ${m} ${v} ${u} ${v}`; return p.col === n.col ? null : <path key={a + b} className={lit?.has(a) && lit.has(b) ? 'on' : ''} d={d} /> })}</svg>
            {[...map.at.values()].sort((a, b) => a.col - b.col || a.y - b.y).map((n) => <button type="button" key={n.id} aria-pressed={picked === n.id} className={`${n.tone} ${lit?.has(n.id) ? 'on' : ''}`} style={{ left: `${n.col * STEP}%`, top: n.y * ROW, width: `${WIDTH}%` }} onClick={() => pick(picked === n.id ? null : n.id)}><span className="sr">{COLUMNS[n.col][1].replace(/s$/, '').replace('ie', 'y')} </span>{n.label.replace('§', '§ ')}</button>)}
          </div></div></div>
        <aside aria-live="polite">{picked ? <Detail id={picked} t={t} near={[...t.links.flatMap(([a, b]) => (a === picked ? [b] : b === picked ? [a] : [])), ...(t.rules[picked] ?? []).map((x) => '§' + x), ...Object.keys(t.rules).filter((x) => t.rules[x].includes(picked.slice(1)))]} onPick={pick} /> : <><h2>Choose an item</h2><p className="muted">Its whole chain lights up: what it comes from, and what must be looked at again when it changes.</p></>}</aside>
      </div>}
      <Suggested t={t} />
      <Gaps t={t} />
    </Page>
  )
}

function Detail({ id, t, near, onPick }: { id: string; t: TraceData; near: string[]; onPick: (id: string) => void }) {
  const w = useWorkspace(), i = t.items.find((x) => x.ref === id), by = t.confirmed.filter((c) => c.test === id || c.requirement === id)
  if (id.startsWith('§')) return <><h2>14 CFR {id.slice(1)}</h2>{t.gaps.unknown_rules.includes(id.slice(1)) ? <p className="caution">This paragraph is not in the regulations of this site. The number may be wrong.</p> : <p><Source citation={id.slice(1)} /></p>}<Near of={near} t={t} onPick={onPick} /></>
  if (!i) return null
  return (
    <><h2>{i.ref}</h2>
      {i.kind === 'requirement' && <p><StateMark s={t.states[id]} /></p>}
      {i.result && <p><span className={`state ${i.result === 'passed' || i.result === 'closed' ? 'ok' : i.result === 'failed' || i.result === 'open' ? 'stop' : 'none'}`}>{{ passed: 'Passed', failed: 'Failed', open: 'Open', closed: 'Closed', unclear: 'Result not clear' }[i.result]}</span></p>}
      {i.text && <p>{i.text}</p>}
      {i.document && <p><Link className="cite" to={`${w.url}/documents/${i.document}?page=${i.page}`}>{i.name}, p. {i.page}</Link></p>}
      {by.map((c) => <p key={c.test + c.requirement} className="note">The link {c.test} to {c.requirement} is not written in a document. {c.by} confirmed it.</p>)}
      <Near of={near} t={t} onPick={onPick} /></>
  )
}
const Near = ({ of, t, onPick }: { of: string[]; t: TraceData; onPick: (id: string) => void }) => of.length > 0 && <><h3>Linked with</h3><ul className="pick">{of.map((x) => { const s = t.states[x]; return <li key={x}><button type="button" onClick={() => onPick(x)}><b>{x.replace('§', '§ ')}</b>{s && <StateMark s={s} />}</button></li> })}</ul></>

function Suggested({ t }: { t: TraceData }) {
  const w = useWorkspace(), { me } = useSession(), may = w.can('researcher') && !me.demo, any = t.gaps.orphan_tests.length > 0
  const q = useQuery({ queryKey: [w.id, 'trace', 'suggestions'], queryFn: () => api<{ test: string; requirements: string[] }[]>(w.api + '/trace/suggestions'), enabled: any })
  const act = useAction((x: { test: string; requirement: string; confirmed: boolean | null }) => api(w.api + '/trace/decisions', 'POST', x), { done: 'Saved' })
  const item = (r: string) => t.items.find((i) => i.ref === r)!
  if (!any && !t.confirmed.length) return null
  return (
    <Block title="Links that nobody wrote" note="These tests name no requirement. The closest texts are proposed, and a person decides. In a published project with known links, the right requirement was among the three proposed for 9 tests in 10.">
      <Problem error={act.error} />
      {any && (!q.data ? <Loading of={q} /> : <ul className="proposals">{q.data.map((s) => <li key={s.test}><div><b>{s.test}</b><p>{item(s.test).text}</p></div><ul>{s.requirements.map((r) => <li key={r}><div><b>{r}</b><p>{item(r).text}</p></div>{may && <span className="actions"><Button aria-label={`Confirm that ${s.test} verifies ${r}`} disabled={act.isPending} onClick={() => act.mutate({ test: s.test, requirement: r, confirmed: true })}><Check size={16} aria-hidden="true" />Confirm</Button><Button kind="quiet" aria-label={`${s.test} does not verify ${r}`} disabled={act.isPending} onClick={() => act.mutate({ test: s.test, requirement: r, confirmed: false })}><X size={16} aria-hidden="true" />No</Button></span>}</li>)}</ul></li>)}</ul>)}
      {t.confirmed.length > 0 && <ul className="lines">{t.confirmed.map((c) => <li key={c.test + c.requirement}><span>{c.test} verifies {c.requirement}</span><span className="muted">Confirmed by {c.by}</span>{may && <Button kind="quiet" aria-label={`Take back the link of ${c.test}`} onClick={() => act.mutate({ ...c, confirmed: null })}>Take back</Button>}</li>)}</ul>}
    </Block>
  )
}

function Gaps({ t }: { t: TraceData }) {
  const g = t.gaps, rows: [string, string[]][] = [
    ['No component named', g.no_component],
    ['An identifier is cited but is in none of the documents that you may read', g.missing.map((m) => `${m.item} cites ${m.identifier}`)],
    ['The same identifier with two different texts', g.twice.map((x) => `${x.identifier}, again in ${x.name}, p. ${x.page}`)],
    ['A rule that this site does not know', g.unknown_rules.map((x) => `14 CFR ${x}`)],
  ]
  const full = rows.filter(([, x]) => x.length)
  return <Block title="Problems in the documents">{!full.length ? <p className="muted">None found.</p> : <ul className="lines">{full.map(([name, list]) => <li key={name}><span>{name}</span><span>{list.slice(0, 12).join('; ')}{list.length > 12 && `, and ${plural(list.length - 12, 'other')}`}</span></li>)}</ul>}</Block>
}

/** In the regulations: which of your own requirements cite the paragraph that changes? */
export function OwnRequirements({ changed }: { changed: string }) {
  const w = useWorkspace(), { data: t } = useTrace(), hit = t ? Object.entries(t.rules).filter(([, rules]) => rules.some((r) => (r + '(').startsWith(changed + '(') || r.startsWith(changed + '(') || changed.startsWith(r + '('))).map(([r]) => r) : []
  if (!hit.length) return null
  return <><h3>In your documents</h3><ul className="lines">{hit.map((r) => { const i = t!.items.find((x) => x.ref === r)!; return <li key={r}><Link className="cite" to={`${w.url}/documents/${i.document}?page=${i.page}`}>{r}</Link><StateMark s={t!.states[r]} /></li> })}</ul></>
}
