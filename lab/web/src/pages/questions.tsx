import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { api } from '../api'
import type { Question, QuestionSet } from '../api'
import { Button, Cite, Confirm, day, Dialog, Empty, Loading, Page, plural, Problem, Select, TextArea, TextField, useAction, useWorkspace } from '../ui'

export function QuestionSets() {
  const w = useWorkspace(), [creating, create] = useState(false)
  const q = useQuery({ queryKey: [w.id, 'sets'], queryFn: () => api<QuestionSet[]>(w.api + '/question-sets') })
  const button = w.can('researcher') && <Button kind="main" onClick={() => create(true)}>New question set</Button>
  return (
    <Page title="Question sets" lead="Questions with a known answer in the regulations, and some with none." actions={button}>
      {creating && <NewSet onClose={() => create(false)} />}
      {!q.data ? <Loading of={q} /> : !q.data.length ? <Empty title="No question set yet" action={button}>Import a file or write the questions here.</Empty> : (
        <div className="scroll"><table><thead><tr><th>Name</th><th>Content</th><th>Status</th><th>Created</th></tr></thead><tbody>{q.data.map((s) => (
          <tr key={s.id}><td><Link className="strong" to={s.id}>{s.name}</Link></td><td>{Object.entries(s.splits).map(([k, c]) => <div key={k}>{k}: {c.answerable} answerable, {c.unanswerable} unanswerable</div>)}{!Object.keys(s.splits).length && <span className="muted">Empty</span>}</td><td>{s.locked ? 'Locked, used by an experiment' : 'Open to changes'}</td><td className="nowrap">{day(s.created_at)}</td></tr>
        ))}</tbody></table></div>
      )}
    </Page>
  )
}

function NewSet({ onClose }: { onClose: () => void }) {
  const w = useWorkspace(), go = useNavigate(), [name, setName] = useState(''), [description, setDescription] = useState(''), [file, setFile] = useState<File | null>(null)
  const m = useAction(async () => api<{ id: string }>(w.api + '/question-sets', 'POST', { name, description, jsonl: file ? await file.text() : '' }), { done: 'Question set created', then: (r) => go(`${w.url}/questions/${r.id}`) })
  return (
    <Dialog title="New question set" onClose={onClose}>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); m.mutate() }}>
        <TextField label="Name" required maxLength={120} value={name} onChange={setName} />
        <TextArea label="How the questions were made" hint="Readers need this to judge the results." maxLength={2000} rows={3} value={description} onChange={setDescription} />
        <div className="field"><label htmlFor="file">Questions file (optional)</label><p className="hint">One JSON object per line, like AeroTrace’s eval/questions.jsonl.</p><input id="file" type="file" accept=".jsonl,.json,.txt" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></div>
        <Problem error={m.error} />
        <div className="actions"><Button type="submit" kind="main" busy={m.isPending}>Create question set</Button><Button onClick={onClose}>Cancel</Button></div>
      </form>
    </Dialog>
  )
}

export function QuestionSetPage() {
  const w = useWorkspace(), { id } = useParams(), url = `${w.api}/question-sets/${id}`, [text, setText] = useState(''), [split, setSplit] = useState(''), [kind, setKind] = useState('')
  const [edit, setEdit] = useState<Question | 'new' | null>(null), [remove, setRemove] = useState<Question | null>(null)
  const q = useQuery({ queryKey: [w.id, 'set', id], queryFn: () => api<QuestionSet & { questions: Question[] }>(url) })
  const rows = useMemo(() => (q.data?.questions ?? []).filter((x) => (!split || x.split === split) && (!kind || (kind === 'yes') === (x.citation !== null)) && `${x.key} ${x.text} ${x.citation}`.toLowerCase().includes(text.toLowerCase())), [q.data, text, split, kind])
  if (!q.data) return <Page title="Question set" back={[w.url + '/questions', 'Question sets']}><Loading of={q} /></Page>
  const s = q.data, open = !s.locked && w.can('researcher')
  return (
    <Page title={s.name} back={[w.url + '/questions', 'Question sets']} lead={s.description || undefined} actions={open && <Button kind="main" onClick={() => setEdit('new')}>Add question</Button>}>
      {s.locked && <p className="note">This set is locked because an experiment uses it. Results stay comparable only if the questions never change.</p>}
      {edit && <Editor url={url} q={edit === 'new' ? null : edit} onClose={() => setEdit(null)} />}
      {remove && <Confirm title={`Delete question ${remove.key}?`} action="Delete question" onClose={() => setRemove(null)} onConfirm={async () => { await api(`${url}/questions/${remove.id}`, 'DELETE'); await q.refetch() }}><p>{remove.text}</p></Confirm>}
      {!s.questions.length ? <Empty title="This set is empty" action={open && <Button kind="main" onClick={() => setEdit('new')}>Add question</Button>}>Add questions one by one, or create another set from a file.</Empty> : <>
        <div className="filters">
          <input type="search" aria-label="Search questions" placeholder="Search questions" value={text} onChange={(e) => setText(e.target.value)} />
          <select aria-label="Split" value={split} onChange={(e) => setSplit(e.target.value)}><option value="">All splits</option>{Object.keys(s.splits).map((x) => <option key={x}>{x}</option>)}</select>
          <select aria-label="Type" value={kind} onChange={(e) => setKind(e.target.value)}><option value="">All questions</option><option value="yes">Answerable</option><option value="no">Unanswerable</option></select>
          <span className="muted">{plural(rows.length, 'question')}</span>
        </div>
        <div className="scroll"><table><thead><tr><th>Key</th><th>Question</th><th>Source</th><th>Key facts</th><th>Split</th>{open && <th><span className="sr">Actions</span></th>}</tr></thead><tbody>{rows.map((x) => (
          <tr key={x.id}><td className="muted">{x.key}</td><td className="wide-cell">{x.text}</td><td className="nowrap">{x.citation ? <Cite>{x.citation}</Cite> : <span className="muted">Unanswerable</span>}</td><td>{x.facts.map((f) => <div key={f}><code>{f}</code></div>)}</td><td>{x.split}</td>
            {open && <td className="nowrap"><Button kind="quiet" aria-label={`Edit ${x.key}`} onClick={() => setEdit(x)}>Edit</Button><Button kind="quiet" aria-label={`Delete ${x.key}`} onClick={() => setRemove(x)}>Delete</Button></td>}</tr>
        ))}</tbody></table></div>
      </>}
    </Page>
  )
}

function Editor({ url, q, onClose }: { url: string; q: Question | null; onClose: () => void }) {
  const [key, setKey] = useState(q?.key ?? ''), [text, setText] = useState(q?.text ?? ''), [answerable, setAnswerable] = useState(q && !q.citation ? 'no' : 'yes')
  const [citation, setCitation] = useState(q?.citation ?? ''), [facts, setFacts] = useState(q?.facts.join('\n') ?? ''), [split, setSplit] = useState(q?.split ?? 'dev'), yes = answerable === 'yes'
  const m = useAction(() => api(url + '/questions' + (q ? '/' + q.id : ''), q ? 'PUT' : 'POST', { key, text, split, citation: yes ? citation : null, facts: yes ? facts.split('\n').map((f) => f.trim()).filter(Boolean) : [] }), { done: 'Question saved', then: onClose })
  return (
    <Dialog title={q ? `Edit ${q.key}` : 'Add question'} onClose={onClose}>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); m.mutate() }}>
        <TextArea label="Question" required minLength={3} maxLength={1000} rows={3} value={text} onChange={setText} />
        <Select label="Do the regulations answer it?" value={answerable} onChange={setAnswerable} options={[['yes', 'Yes'], ['no', 'No, the system should refuse']]} />
        {yes && <><TextField label="Source paragraph" required placeholder="25.631" maxLength={64} value={citation} onChange={setCitation} />
          <TextArea label="Key facts" hint="One per line. All must appear in a correct answer. Use | between accepted alternatives. Write numbers as digits." rows={3} required value={facts} onChange={setFacts} /></>}
        <div className="pair"><TextField label="Key" required maxLength={64} pattern="[A-Za-z0-9._\-]+" title="Letters, digits, dots, dashes" value={key} onChange={setKey} /><TextField label="Split" required maxLength={20} pattern="[A-Za-z0-9_\-]+" value={split} onChange={setSplit} /></div>
        <Problem error={m.error} />
        <div className="actions"><Button type="submit" kind="main" busy={m.isPending}>Save question</Button><Button onClick={onClose}>Cancel</Button></div>
      </form>
    </Dialog>
  )
}
