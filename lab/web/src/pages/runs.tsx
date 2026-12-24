import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { useParams, useSearchParams } from 'react-router'
import { api } from '../api'
import type { Item, Outcome, RunDetail, Verdict } from '../api'
import { Evidence } from '../charts'
import { Block, Button, ButtonLink, Cite, Empty, Loading, Mark, ModelCaution, modelStory, OUTCOMES, Page, percent, plural, Problem, seconds, systemName, TextArea, useAction, useWorkspace } from '../ui'

const VERDICTS: [Verdict, string][] = [['correct', 'Correct'], ['partial', 'Partly correct'], ['incorrect', 'Incorrect'], ['unsure', 'Not sure']]
const verdictName = (v: Verdict) => VERDICTS.find(([k]) => k === v)![1]

export function RunPage() {
  const w = useWorkspace(), { id } = useParams(), [params, setParams] = useSearchParams()
  const q = useQuery({ queryKey: [w.id, 'run', id], queryFn: () => api<RunDetail>(`${w.api}/runs/${id}`) })
  const only = params.get('show') as Outcome | null, key = params.get('q'), [text, setText] = useState('')
  const items = useMemo(() => (q.data?.items ?? []).filter((i) => (!only || i.outcome === only) && `${i.key} ${i.question} ${i.citation}`.toLowerCase().includes(text.toLowerCase())), [q.data, only, text])
  if (!q.data) return <Page title="Run"><Loading of={q} /></Page>
  const r = q.data, chosen = items.find((i) => i.key === key) ?? items[0], a = r.agreement
  const set = (k: string, v: string | null) => setParams((p) => { if (v) p.set(k, v); else p.delete(k); if (k === 'show') p.delete('q'); return p }, { replace: true })
  const tally = (o: Outcome) => r.items.filter((i) => i.outcome === o).length
  return (
    <Page title={systemName(r.system)} back={[`${w.url}/experiments/${r.experiment.id}`, r.experiment.name]} lead={<>{modelStory(r.model, [r]).name}, typical answer time {seconds(r.metrics!.latency_ms).toLowerCase()}</>}
      actions={w.can('researcher') && r.items.some((i) => i.answer && i.citation) && <ButtonLink kind="main" to="review">Review answers blind</ButtonLink>}>
      <ModelCaution planned={r.model} runs={[r]} />
      <Evidence runs={[r]} note={false} />
      {a.judged > 0 && <p className="note">People agree with the automatic score on {a.same} of {plural(a.judged, 'verdict')} ({percent(a.same / a.judged)}){a.kappa !== null && <>, Cohen’s kappa {a.kappa.toFixed(2)}</>}.</p>}
      <div className="filters">
        <div className="choice" role="group" aria-label="Show answers">
          <button type="button" aria-pressed={!only} onClick={() => set('show', null)}>All {r.items.length}</button>
          {(Object.keys(OUTCOMES) as Outcome[]).filter((o) => tally(o)).map((o) => <button type="button" key={o} aria-pressed={only === o} onClick={() => set('show', o)}><Mark outcome={o} text /> {tally(o)}</button>)}
        </div>
        <input type="search" aria-label="Search questions" placeholder="Search questions" value={text} onChange={(e) => setText(e.target.value)} />
      </div>
      {!chosen ? <Empty title="No answer matches">Change the filter or the search.</Empty> : (
        <div className="split">
          <ul className="pick" aria-label="Questions">{items.map((i) => <li key={i.id}><button type="button" aria-current={i === chosen || undefined} onClick={() => { set('q', i.key); if (matchMedia('(max-width: 860px)').matches) document.getElementById('answer')?.scrollIntoView() }}><Mark outcome={i.outcome} /><span>{i.question}</span></button></li>)}</ul>
          <Answer key={chosen.id} item={chosen} />
        </div>
      )}
    </Page>
  )
}

function Answer({ item: i }: { item: Item }) {
  const kept = i.claims.filter((c) => c.kept), removed = i.claims.filter((c) => !c.kept)
  return (
    <article id="answer" className="answer">
      <p><Mark outcome={i.outcome} text /> <span className="muted">{i.key}</span></p>
      <h2>{i.question}</h2>
      {kept.length ? <ul className="claims">{kept.map((c, n) => <li key={n}><p>{c.text}</p>{c.citation && <Cite>{c.citation}</Cite>}</li>)}</ul>
        : i.answer ? <p className="prose">{i.answer}</p>
        : <p className="muted">{i.outcome === 'refused' || i.outcome === 'missed' ? 'The system gave no answer.' : 'The system showed the best passage, word for word. The results file does not include its text.'}</p>}
      {removed.length > 0 && <><h3>Removed before the user saw them</h3><ul className="claims removed">{removed.map((c, n) => <li key={n}><p>{c.text}</p><span className="muted">{c.reason}{c.citation && <>, <Cite>{c.citation}</Cite></>}</span></li>)}</ul></>}
      <h3>Expected</h3>
      {i.citation ? <p><Cite>{i.citation}</Cite> with {i.facts.map((f, n) => <span key={f}>{n > 0 && ' and '}<code>{f}</code></span>)}</p> : <p>No answer: the regulations do not cover this question.</p>}
      {i.reviews.length > 0 && <><h3>Human verdicts</h3><ul className="lines">{i.reviews.map((v, n) => <li key={n}><span>{v.mine ? 'You' : v.by}: {verdictName(v.verdict)}{v.note && `. ${v.note}`}</span></li>)}</ul></>}
      {i.latency_ms !== null && <p className="muted">Answered in {seconds(i.latency_ms)}</p>}
    </article>
  )
}

type Next = { total: number; done: number; item: { id: string; question: string; citation: string; answer: string } | null }
export function BlindReview() {
  const w = useWorkspace(), { id } = useParams(), [note, setNote] = useState('')
  const q = useQuery({ queryKey: [w.id, 'review', id], queryFn: () => api<Next>(`${w.api}/runs/${id}/review`), staleTime: 0 })
  const item = q.data?.item
  const m = useAction((v: Verdict) => api(`${w.api}/items/${item!.id}/review`, 'PUT', { verdict: v, note }), { then: () => setNote('') })
  useEffect(() => {
    const f = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest('input,textarea,select') || e.ctrlKey || e.metaKey || e.altKey || e.repeat) return
      const v = VERDICTS[Number(e.key) - 1]; if (v && item && !m.isPending) m.mutate(v[0])
    }
    addEventListener('keydown', f); return () => removeEventListener('keydown', f)
  })
  const section = item?.citation.match(/\d+\.\d+[a-z]?/)?.[0]
  if (!q.data) return <Page title="Blind review" back={[`${w.url}/runs/${id}`, 'Back to the run']}><Loading of={q} /></Page>
  return (
    <Page title="Blind review" back={[`${w.url}/runs/${id}`, 'Back to the run']} lead="Judge the answer against the regulation. The automatic score stays hidden so that it cannot influence you.">
      <div className="progress"><progress max={q.data.total} value={q.data.done} aria-label="Answers judged" /><span>{q.data.done} of {q.data.total} judged</span></div>
      {!item ? <Empty title="All answers are judged" action={<ButtonLink kind="main" to={`${w.url}/runs/${id}`}>See the agreement</ButtonLink>}>Your verdicts are now compared with the automatic score.</Empty> : (
        <div className="judge">
          <section><h2>{item.question}</h2><blockquote>{item.answer}</blockquote>
            <TextArea label="Note (optional)" rows={2} maxLength={2000} value={note} onChange={setNote} />
            <div className="verdicts">{VERDICTS.map(([v, t], n) => <Button key={v} busy={m.isPending} onClick={() => m.mutate(v)}><kbd aria-hidden="true">{n + 1}</kbd>{t}</Button>)}</div>
            <Problem error={m.error} />
          </section>
          {section && <Block title="What the regulation says"><p><Cite>{item.citation}</Cite></p><Text section={section} /></Block>}
        </div>
      )}
    </Page>
  )
}
function Text({ section }: { section: string }) {
  const q = useQuery({ queryKey: ['section', section], queryFn: () => api<{ paragraphs: { path: string[]; text: string }[] }>(`/regulations/sections/${section}`), staleTime: Infinity })
  if (!q.data) return <Loading of={q} />
  return <div className="law small" tabIndex={0} role="region" aria-label="Regulation text">{q.data.paragraphs.map((p, n) => <p key={n} className={`in${Math.max(0, p.path.length - 1)}`}>{p.path.length > 0 && <b>({p.path.at(-1)}) </b>}{p.text}</p>)}</div>
}
