import { useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router'
import { api } from '../api'
import type { Comparison, ExperimentDetail } from '../api'
import { Evidence } from '../charts'
import { Block, Button, day, Loading, ModelCaution, modelStory, Page, plural, systemName, useWorkspace } from '../ui'
import { verdict } from './compare'
import { Outcomes } from './experiments'

export function Report() {
  const w = useWorkspace(), { id } = useParams(), url = `${w.api}/experiments/${id}`
  const q = useQuery({ queryKey: [w.id, 'experiment', id], queryFn: () => api<ExperimentDetail>(url) })
  const done = (q.data?.runs ?? []).filter((r) => r.status === 'complete'), base = done.find((r) => r.system === 'naive_rag') ?? done[0]
  const others = done.filter((r) => r !== base).slice(0, 4), ids = base ? [base, ...others].map((r) => 'run=' + r.id).join('&') : ''
  const c = useQuery({ queryKey: [w.id, 'compare', ids], queryFn: () => api<Comparison>(`${w.api}/compare?${ids}`), enabled: others.length > 0 })
  if (!q.data) return <Page title="Report"><Loading of={q} /></Page>
  const e = q.data, n = done[0]?.metrics
  return (
    <div className="report">
      <Page title={e.name} back={[`${w.url}/experiments/${e.id}`, 'Experiment']} actions={<Button kind="main" onClick={() => print()}>Print or save as PDF</Button>}>
        <dl className="meta">
          <div><dt>Language model</dt><dd>{modelStory(e.model, done).name}</dd></div><div><dt>Questions</dt><dd>{e.question_set.name}, {e.split} split</dd></div>
          <div><dt>Planned by</dt><dd>{e.created_by}, {day(e.created_at)}</dd></div>{done[0]?.completed_at && <div><dt>Results received</dt><dd>{day(done[0].completed_at)}</dd></div>}
        </dl>
        <Block title="Hypothesis"><p className="prose">{e.hypothesis || 'No hypothesis was written before the results arrived.'}</p></Block>
        {!done.length ? <Block title="Results"><p>No result has arrived yet.</p></Block> : <>
          <Block title="Results"><ModelCaution planned={e.model} runs={done} /><Evidence runs={done} note={false} /><Outcomes url={url} runs={done} /></Block>
          {c.data && <Block title={`Differences from ${systemName(base!.system)}`}><ul className="lines findings">{c.data.runs.slice(1).map((r, i) => <li key={r.id}><b>{systemName(r.system)}</b><span>{verdict(c.data!.differences[i + 1]!.correct, systemName(base!.system), 'correct answers')}</span><span>{verdict(c.data!.differences[i + 1]!.refused, systemName(base!.system), 'right refusals')}</span></li>)}</ul></Block>}
          <Block title="Conclusion"><p className="prose">{e.conclusion || 'Not written yet.'}</p></Block>
          <Block title="Method"><p className="prose">Each system answered the same {plural(e.questions, 'question')}{n?.correct && n.false_answers ? `: ${n.correct.n} that the regulations answer and ${n.false_answers.n} that they do not` : ''}. An answer is correct when it contains every key fact recorded for the question; extra statements are not penalised. Intervals are 95% Wilson intervals. Differences use the exact McNemar test, without correction for multiple comparisons.</p></Block>
        </>}
        {Object.keys(e.config).length > 0 && <Block title="Settings"><dl className="pairs">{Object.entries(e.config).map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{String(v)}</dd></div>)}</dl></Block>}
      </Page>
    </div>
  )
}
