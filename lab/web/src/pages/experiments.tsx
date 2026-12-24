import { useQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router'
import { api } from '../api'
import type { Experiment, ExperimentDetail, OutcomeRow, QuestionSet } from '../api'
import { Evidence, OutcomeMap } from '../charts'
import { Block, Button, ButtonLink, Confirm, day, Empty, KNOWN_SYSTEMS, Loading, ModelCaution, Page, plural, Problem, seconds, Select, systemName, TextArea, TextField, useAction, useWorkspace } from '../ui'

export function Experiments() {
  const w = useWorkspace(), q = useQuery({ queryKey: [w.id, 'experiments'], queryFn: () => api<Experiment[]>(w.api + '/experiments') })
  const create = w.can('researcher') && <ButtonLink kind="main" to="new">New experiment</ButtonLink>
  return (
    <Page title="Experiments" lead="One experiment tests several systems on the same questions with the same model." actions={create}>
      {!q.data ? <Loading of={q} /> : !q.data.length ? <Empty title="No experiment yet" action={create}>Plan one, run it in your notebook, then bring the results back here.</Empty> : (
        <div className="scroll"><table>
          <thead><tr><th>Experiment</th><th>Model</th><th>Questions</th><th>Results</th><th>Created</th></tr></thead>
          <tbody>{q.data.map((e) => {
            const done = e.runs.filter((r) => r.status === 'complete').length
            return (
              <tr key={e.id}><td><Link className="strong" to={e.id}>{e.name}</Link></td><td>{e.model}</td><td>{e.question_set.name}, {e.split}</td>
                <td className={done < e.runs.length ? 'wait' : ''}>{done === e.runs.length ? 'Complete' : `${done} of ${plural(e.runs.length, 'run')}`}</td><td className="nowrap">{day(e.created_at)}<br /><span className="muted">{e.created_by}</span></td></tr>
            )
          })}</tbody>
        </table></div>
      )}
    </Page>
  )
}

type Row = { k: string; v: string }
const value = (v: string) => (v.trim() !== '' && !Number.isNaN(Number(v)) ? Number(v) : v === 'true' ? true : v === 'false' ? false : v)

export function NewExperiment() {
  const w = useWorkspace(), go = useNavigate(), from = (useLocation().state as { from?: ExperimentDetail } | null)?.from
  const sets = useQuery({ queryKey: [w.id, 'sets'], queryFn: () => api<QuestionSet[]>(w.api + '/question-sets') })
  const [name, setName] = useState(from ? `${from.name} (repeat)` : ''), [hypothesis, setHypothesis] = useState(from?.hypothesis ?? ''), [model, setModel] = useState(from?.model ?? '')
  const [chosenSet, setSet] = useState(from?.question_set.id ?? ''), [chosenSplit, setSplit] = useState(from?.split ?? '')
  const [systems, setSystems] = useState<string[]>(from?.runs.map((r) => r.system) ?? ['closed_book', 'naive_rag', 'aerotrace']), [other, setOther] = useState('')
  const [config, setConfig] = useState<Row[]>(from ? Object.entries(from.config).map(([k, v]) => ({ k, v: String(v) })) : [{ k: 'passages', v: '5' }, { k: 'refusal_threshold', v: '0.25' }])
  const set = sets.data?.find((s) => s.id === chosenSet) ?? sets.data?.[0]
  const splits = Object.keys(set?.splits ?? {}).sort().reverse(), split = splits.includes(chosenSplit) ? chosenSplit : (splits.includes('test') ? 'test' : splits[0] ?? '')
  const m = useAction(() => api<{ id: string }>(w.api + '/experiments', 'POST', {
    name, hypothesis, model, systems, question_set_id: set!.id, split, config: Object.fromEntries(config.filter((r) => r.k.trim()).map((r) => [r.k.trim(), value(r.v)])),
  }), { done: 'Experiment created', then: (r) => go(`${w.url}/experiments/${r.id}`) })
  if (!sets.data) return <Page title="New experiment"><Loading of={sets} /></Page>
  if (!w.can('researcher')) return <Page title="New experiment"><p>Your role is viewer. Ask an owner for the researcher role to create experiments.</p></Page>
  if (!set || !splits.length) return <Page title="New experiment"><Empty title="Questions come first" action={<ButtonLink kind="main" to={w.url + '/questions'}>Open question sets</ButtonLink>}>Create a question set with at least one question, then plan the experiment.</Empty></Page>
  const c = set.splits[split], toggle = (s: string) => setSystems(systems.includes(s) ? systems.filter((x) => x !== s) : [...systems, s])
  const addOther = () => { const s = other.trim(); if (s && !systems.includes(s)) setSystems([...systems, s]); setOther('') }
  return (
    <Page title="New experiment" back={[w.url + '/experiments', 'Experiments']}>
      <form className="form" onSubmit={(e) => { e.preventDefault(); m.mutate() }}>
        <fieldset><legend>What you want to learn</legend>
          <TextField label="Name" required maxLength={120} value={name} onChange={setName} placeholder="Qwen3-4B against 0.6B" />
          <TextArea label="Hypothesis" hint="Write it before you see any result. It is frozen when the first results arrive." maxLength={4000} value={hypothesis} onChange={setHypothesis} />
        </fieldset>
        <fieldset><legend>Questions</legend>
          <Select label="Question set" value={set.id} onChange={setSet} options={sets.data.filter((s) => Object.keys(s.splits).length).map((s) => [s.id, s.name])} />
          <Select label="Split" hint={`${c.answerable} answerable and ${c.unanswerable} unanswerable. Keep the test split for the final measurement.`} value={split} onChange={setSplit} options={splits.map((s) => [s, s])} />
          {!set.locked && <p className="note">Creating the experiment locks this set, so every later run answers the same questions.</p>}
        </fieldset>
        <fieldset><legend>Model and systems</legend>
          <TextField label="Language model" required maxLength={120} value={model} onChange={setModel} placeholder="Qwen/Qwen3-4B" />
          <div className="field"><span className="label">Systems to compare</span><p className="hint">The names must match those in your results file.</p>
            <div className="checks">{[...KNOWN_SYSTEMS, ...systems.filter((s) => !KNOWN_SYSTEMS.includes(s))].map((s) => (
              <label key={s}><input type="checkbox" checked={systems.includes(s)} onChange={() => toggle(s)} /><span>{systemName(s)}</span><code>{s}</code></label>
            ))}</div>
            <div className="inline"><input aria-label="Another system" placeholder="Another system name" maxLength={60} value={other} onChange={(e) => setOther(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addOther() } }} /><Button onClick={addOther} disabled={!other.trim()}>Add system</Button></div>
          </div>
        </fieldset>
        <fieldset><legend>Settings to record</legend><p className="hint">Anything someone would need to repeat the run.</p>
          {config.map((r, i) => (
            <div className="inline" key={i}>
              <input aria-label={`Setting ${i + 1} name`} placeholder="Name" maxLength={60} value={r.k} onChange={(e) => setConfig(config.map((x, j) => (j === i ? { ...x, k: e.target.value } : x)))} />
              <input aria-label={`Setting ${i + 1} value`} placeholder="Value" maxLength={500} value={r.v} onChange={(e) => setConfig(config.map((x, j) => (j === i ? { ...x, v: e.target.value } : x)))} />
              <Button kind="quiet" onClick={() => setConfig(config.filter((_, j) => j !== i))}>Remove</Button>
            </div>
          ))}
          <Button onClick={() => setConfig([...config, { k: '', v: '' }])}>Add setting</Button>
        </fieldset>
        <Problem error={m.error} />
        <div className="actions"><Button type="submit" kind="main" busy={m.isPending} disabled={!systems.length}>Create experiment</Button><ButtonLink to={w.url + '/experiments'}>Cancel</ButtonLink></div>
      </form>
    </Page>
  )
}

export function ExperimentPage() {
  const w = useWorkspace(), { id } = useParams(), go = useNavigate(), url = `${w.api}/experiments/${id}`, [asking, ask] = useState(false)
  const q = useQuery({ queryKey: [w.id, 'experiment', id], queryFn: () => api<ExperimentDetail>(url) })
  if (!q.data) return <Page title="Experiment" back={[w.url + '/experiments', 'Experiments']}><Loading of={q} /></Page>
  const e = q.data, done = e.runs.filter((r) => r.status === 'complete'), waiting = e.runs.filter((r) => r.status === 'awaiting')
  return (
    <Page title={e.name} back={[w.url + '/experiments', 'Experiments']} lead={<>{e.model} on {e.questions} questions from <Link to={`${w.url}/questions/${e.question_set.id}`}>{e.question_set.name}</Link>, {e.split} split</>}
      actions={<>
        {done.length > 1 && <ButtonLink kind="main" to={`${w.url}/compare?${done.slice(0, 5).map((r) => 'run=' + r.id).join('&')}`}>Compare runs</ButtonLink>}
        {done.length > 0 && <ButtonLink to="report">Report</ButtonLink>}
        {w.can('researcher') && <Button onClick={() => go(w.url + '/experiments/new', { state: { from: e } })}>Duplicate</Button>}
        {(w.can('owner') || (w.can('researcher') && !done.length)) && <Button onClick={() => ask(true)}>Delete</Button>}
      </>}>
      {asking && <Confirm title="Delete this experiment?" action="Delete experiment" onClose={() => ask(false)} onConfirm={async () => { await api(url, 'DELETE'); go(w.url + '/experiments') }}><p>Its runs, answers and human verdicts are deleted for everyone. This cannot be undone.</p></Confirm>}
      <Block title="Hypothesis">{done.length || !w.can('researcher') ? <p className="prose">{e.hypothesis || <span className="muted">None was written before the results arrived.</span>}</p> : <Note url={url} field="hypothesis" text={e.hypothesis} label="Hypothesis" />}</Block>
      {waiting.length > 0 && <Waiting e={e} url={url} names={waiting.map((r) => r.system)} />}
      {done.length > 0 && <>
        <Block title="Results"><ModelCaution planned={e.model} runs={done} /><Evidence runs={e.runs} /><Outcomes url={url} runs={done} /></Block>
        <Block title="Runs" actions={<a href={`/api${url}/results.csv`} download>Download all answers (CSV)</a>}><div className="scroll"><table>
          <thead><tr><th>System</th><th className="r">Correct</th><th className="r">Wrong</th><th className="r">No answer</th><th className="r">False answers</th><th className="r">Typical time</th></tr></thead>
          <tbody>{done.map((r) => { const m = r.metrics!; const cell = (x: typeof m.correct) => (x ? `${x.k} of ${x.n}` : '') ; return (
            <tr key={r.id}><td><Link className="strong" to={`${w.url}/runs/${r.id}`}>{systemName(r.system)}</Link></td><td className="r">{cell(m.correct)}</td><td className="r">{cell(m.wrong)}</td><td className="r">{cell(m.missed)}</td><td className="r">{cell(m.false_answers)}</td><td className="r">{seconds(m.latency_ms)}</td></tr>
          ) })}</tbody></table></div>
        </Block>
        <Block title="Conclusion">{w.can('researcher') ? <Note url={url} field="conclusion" text={e.conclusion} label="Conclusion" placeholder="What did you learn, and what remains uncertain?" /> : <p className="prose">{e.conclusion || <span className="muted">Not written yet.</span>}</p>}</Block>
      </>}
      <Block title="Settings">{Object.keys(e.config).length ? <dl className="pairs">{Object.entries(e.config).map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{String(v)}</dd></div>)}</dl> : <p className="muted">No setting was recorded.</p>}</Block>
    </Page>
  )
}

export function Outcomes({ url, runs }: { url: string; runs: ExperimentDetail['runs'] }) {
  const q = useQuery({ queryKey: ['outcomes', url, runs.length], queryFn: () => api<{ rows: OutcomeRow[] }>(url + '/outcomes') })
  return q.data ? <OutcomeMap runs={runs} rows={q.data.rows} /> : <Loading of={q} />
}

function Note({ url, field, text, label, placeholder }: { url: string; field: string; text: string; label: string; placeholder?: string }) {
  const [draft, set] = useState(text), m = useAction(() => api(url, 'PATCH', { [field]: draft }), { done: `${label} saved` })
  return <div className="stack"><textarea aria-label={label} rows={4} placeholder={placeholder} value={draft} onChange={(e) => set(e.target.value)} /><Problem error={m.error} />{draft !== text && <div className="actions"><Button kind="main" busy={m.isPending} onClick={() => m.mutate()}>Save {label.toLowerCase()}</Button><Button onClick={() => set(text)}>Undo changes</Button></div>}</div>
}

function Waiting({ e, url, names }: { e: ExperimentDetail; url: string; names: string[] }) {
  const w = useWorkspace(), input = useRef<HTMLInputElement>(null), [over, setOver] = useState(false)
  const m = useAction((f: Blob) => api(url + '/results', 'POST', f), { done: 'Results added' })
  const p = useAction(async () => {
    const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([JSON.stringify(await api(url + '/pack'), null, 1)], { type: 'application/json' }))
    a.download = `pack-${e.id.slice(0, 8)}.json`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000)
  })
  return (
    <Block title={`Waiting for ${plural(names.length, 'run')}`} note={names.map(systemName).join(', ')}>
      <ol className="steps">
        <li><h3>Take the questions</h3><p>The pack holds the questions and settings. It leaves out the expected answers, so the model cannot see them.</p><Button busy={p.isPending} onClick={() => p.mutate()}>Download question pack</Button><Problem error={p.error} /></li>
        <li><h3>Run the model</h3><p>Use your own notebook, on Kaggle or elsewhere. AeroTrace’s <code>eval/run_answers.py</code> already writes a file this page accepts.</p></li>
        <li><h3>Add the results</h3>
          {w.can('researcher') ? <>
            <div className={`drop ${over ? 'over' : ''}`} onDragOver={(x) => { x.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)} onDrop={(x) => { x.preventDefault(); setOver(false); const f = x.dataTransfer.files[0]; if (f) m.mutate(f) }}>
              <input ref={input} type="file" accept=".json,application/json" hidden onChange={(x) => { const f = x.target.files?.[0]; if (f) m.mutate(f); x.target.value = '' }} />
              <Button kind="main" busy={m.isPending} onClick={() => input.current?.click()}>{m.isPending ? 'Checking the file' : 'Choose results file'}</Button><span>or drop the JSON file here</span>
            </div>
            <Problem error={m.error} />
            <p className="note">To send results straight from the notebook, create an <Link to={w.url + '/tokens'}>API token</Link> and run:</p>
            <pre>{`python push_results.py results.json \\\n  --to ${location.origin}/api/ingest/experiments/${e.id}/results`}</pre>
          </> : <p className="muted">A researcher or an owner can add results.</p>}
        </li>
      </ol>
    </Block>
  )
}
