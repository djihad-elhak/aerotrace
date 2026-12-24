import { useQuery } from '@tanstack/react-query'
import { Fragment, useState } from 'react'
import { useSearchParams } from 'react-router'
import { api } from '../api'
import type { Comparison, LabelledRun, Paired } from '../api'
import { Evidence } from '../charts'
import { Block, ButtonLink, Choice, Cite, Empty, Loading, Mark, Page, plural, systemName, useWorkspace } from '../ui'

const sameQuestions = (a: LabelledRun, b: LabelledRun) => a.question_set.id === b.question_set.id && a.split === b.split

export function Compare() {
  const w = useWorkspace(), [params, setParams] = useSearchParams(), ids = params.getAll('run')
  const all = useQuery({ queryKey: [w.id, 'runs'], queryFn: () => api<LabelledRun[]>(w.api + '/runs') })
  const q = useQuery({ queryKey: [w.id, 'compare', ...ids], queryFn: () => api<Comparison>(`${w.api}/compare?${ids.map((i) => 'run=' + i).join('&')}`), enabled: ids.length > 1, placeholderData: (d) => d })
  if (!all.data) return <Page title="Compare runs"><Loading of={all} /></Page>
  const first = all.data.find((r) => r.id === ids[0]), pick = (next: string[]) => setParams(next.map((i): [string, string] => ['run', i]), { replace: true })
  const picked = all.data.filter((r) => ids.includes(r.id)), several = new Set(picked.map((r) => r.experiment.id)).size > 1
  const groups = (rows: LabelledRun[]) => [...Map.groupBy(rows, (r) => r.experiment.id).values()]
  const label = (r: LabelledRun) => (several ? `${systemName(r.system)}, ${r.experiment.name}` : systemName(r.system))
  return (
    <Page title="Compare runs" lead="Differences are measured question by question, against the baseline.">
      {all.data.length < 2 ? <Empty title="Two finished runs are needed" action={<ButtonLink kind="main" to={w.url + '/experiments'}>Open experiments</ButtonLink>}>Add results to an experiment that tests at least two systems.</Empty> : <>
        <div className="compare-pick">
          <div className="field"><label htmlFor="base">Baseline</label>
            <select id="base" value={ids[0] ?? ''} onChange={(e) => { const b = all.data.find((r) => r.id === e.target.value)!; pick([b.id, ...ids.slice(1).filter((i) => i !== b.id && all.data.some((r) => r.id === i && sameQuestions(r, b)))]) }}>
              <option value="" disabled>Choose a run</option>{groups(all.data).map((g) => <optgroup key={g[0].experiment.id} label={g[0].experiment.name}>{g.map((r) => <option key={r.id} value={r.id}>{systemName(r.system)}</option>)}</optgroup>)}
            </select></div>
          {first && <div className="field"><span className="label">Compared with</span><div className="groups">{groups(all.data.filter((r) => r.id !== first.id && sameQuestions(r, first))).map((g) => <div className="checks" role="group" aria-label={g[0].experiment.name} key={g[0].experiment.id}><p className="muted">{g[0].experiment.name}</p>{g.map((r) => (
            <label key={r.id}><input type="checkbox" checked={ids.includes(r.id)} disabled={!ids.includes(r.id) && ids.length >= 5} onChange={() => pick(ids.includes(r.id) ? ids.filter((i) => i !== r.id) : [...ids, r.id])} /><span>{systemName(r.system)}</span></label>
          ))}</div>)}</div></div>}
        </div>
        {ids.length > 1 && (q.data && !q.error ? <Result c={q.data} label={label} /> : <Loading of={q} />)}
        {ids.length === 1 && <p className="muted">Choose at least one run to compare with the baseline.</p>}
      </>}
    </Page>
  )
}

export function verdict(p: Paired | null, base: string, what: string) {
  if (!p) return null
  const d = Math.abs(p.difference), n = p.gained + p.lost
  if (!n) return `Same ${what} as ${base} on every question.`
  const clear = p.p_value < 0.05
  return `${what[0].toUpperCase() + what.slice(1)}: ${p.difference < 0 ? 'down' : 'up'} ${Math.round(d * 100)} points (${p.gained} gained, ${p.lost} lost). ${clear ? 'The difference is unlikely to be chance' : 'This could be chance'} (p ${p.p_value < 0.001 ? 'below 0.001' : '= ' + p.p_value.toFixed(3)}).`
}

function Result({ c, label }: { c: Comparison; label: (r: LabelledRun) => string }) {
  const [show, setShow] = useState<'changed' | 'all'>('changed'), [open, setOpen] = useState<string | null>(null)
  const base = label(c.runs[0]), changed = c.rows.filter((r) => r.cells.some((x) => x.outcome !== r.cells[0].outcome)), rows = show === 'all' ? c.rows : changed
  return <>
    <Block title="Evidence"><Evidence runs={c.runs.map((r) => ({ ...r, label: label(r) }))} /></Block>
    <Block title={`Against ${base}`} note="Exact McNemar test on the same questions. With several comparisons at once, treat a p value just below 0.05 with care.">
      <ul className="lines findings">{c.runs.slice(1).map((r, i) => <li key={r.id}><b>{label(r)}</b><span>{verdict(c.differences[i + 1]!.correct, base, 'correct answers')}</span><span>{verdict(c.differences[i + 1]!.refused, base, 'right refusals')}</span></li>)}</ul>
    </Block>
    <Block title="Question by question" note={show === 'all' ? 'A bar in the margin marks a question where the runs differ.' : undefined}
      actions={<Choice label="Questions shown" value={show} onChange={setShow} options={[['changed', `Different ${changed.length}`], ['all', `All ${c.rows.length}`]]} />}>
      {!rows.length ? <p className="muted">The runs have the same outcome on all {plural(c.rows.length, 'question')}.</p> : (
        <div className="scroll"><table className="matrix">
          <thead><tr><th>Question</th>{c.runs.map((r) => <th key={r.id} className="c">{label(r)}</th>)}</tr></thead>
          <tbody>{rows.map((r) => <Fragment key={r.key}>
            <tr className={r.cells.some((x) => x.outcome !== r.cells[0].outcome) ? 'changed' : ''}>
              <td><button type="button" className="row" aria-expanded={open === r.key} onClick={() => setOpen(open === r.key ? null : r.key)}>{r.question}</button></td>
              {r.cells.map((x, i) => <td key={i} className="c"><Mark outcome={x.outcome} /></td>)}
            </tr>
            {open === r.key && <tr className="detail"><td colSpan={c.runs.length + 1}><p>{r.citation ? <>Expected source: <Cite>{r.citation}</Cite></> : 'The regulations do not cover this question.'}</p>
              <dl>{r.cells.map((x, i) => <div key={i}><dt>{label(c.runs[i])}</dt><dd><Mark outcome={x.outcome} text /><p>{x.answer || <span className="muted">No text recorded</span>}</p></dd></div>)}</dl></td></tr>}
          </Fragment>)}</tbody>
        </table></div>
      )}
      <p className="legend">{(['correct', 'wrong', 'missed', 'refused', 'false_answer'] as const).map((o) => <Mark key={o} outcome={o} text />)}</p>
    </Block>
  </>
}
