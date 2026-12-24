import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { api } from '../api'
import type { Event, Experiment } from '../api'
import { Evidence } from '../charts'
import { Block, ButtonLink, Empty, Loading, modelStory, moment, Page, plural, systemName, useWorkspace } from '../ui'

type Summary = { experiments: number; runs_complete: number; runs_awaiting: number; question_sets: number; reviews: number; activity: Event[] }
const ACTIONS: Record<string, string> = {
  'auth.login': 'signed in', 'experiment.created': 'created the experiment', 'experiment.deleted': 'deleted the experiment', 'experiment.notes_changed': 'edited the notes of',
  'results.imported': 'added results to', 'questions.created': 'created the question set', 'report.approved': 'approved the agent report', 'report.deleted': 'deleted the agent report', 'member.invited': 'invited', 'member.joined': 'joined as',
  'member.removed': 'removed', 'member.role_changed': 'changed the role of', 'member.invite_cancelled': 'cancelled the invitation of', 'document.added': 'added', 'document.shared': 'shared', 'document.deleted': 'deleted', 'trace.decided': 'decided on', 'token.created': 'created the API token', 'token.revoked': 'revoked the API token',
}
export const sentence = (e: Event) => `${ACTIONS[e.action] ?? e.action} ${e.target}`

export function Overview() {
  const w = useWorkspace()
  const s = useQuery({ queryKey: [w.id, 'overview'], queryFn: () => api<Summary>(w.api + '/overview') })
  const x = useQuery({ queryKey: [w.id, 'experiments'], queryFn: () => api<Experiment[]>(w.api + '/experiments') })
  if (!s.data || !x.data) return <Page title={w.name}><Loading of={s.error ? s : x} /></Page>
  const latest = x.data.find((e) => e.runs.some((r) => r.status === 'complete')), waiting = x.data.filter((e) => e.runs.some((r) => r.status === 'awaiting'))
  const o = s.data
  return (
    <Page title={w.name} lead={`${plural(o.experiments, 'experiment')} on ${plural(o.question_sets, 'question set')}, with ${plural(o.reviews, 'human verdict')} so far.`}
      actions={w.can('researcher') && <ButtonLink kind="main" to={w.url + '/experiments/new'}>New experiment</ButtonLink>}>
      {!x.data.length && <Empty title="Start with a question set" action={<ButtonLink kind="main" to={w.url + '/questions'}>Open question sets</ButtonLink>}>An experiment needs questions with known answers. Import a set, then plan the systems you want to test.</Empty>}
      {latest && (
        <Block title="Latest evidence" note={<><Link to={`${w.url}/experiments/${latest.id}`}>{latest.name}</Link>, measured with {modelStory(latest.model, latest.runs).name}</>}>
          <Evidence runs={latest.runs} />
        </Block>
      )}
      <div className="two">
        <Block title="Waiting for results">
          {waiting.length ? <ul className="lines">{waiting.map((e) => (
            <li key={e.id}><Link to={`${w.url}/experiments/${e.id}`}>{e.name}</Link><span className="muted">{e.runs.filter((r) => r.status === 'awaiting').map((r) => systemName(r.system)).join(', ')}</span></li>
          ))}</ul> : <p className="muted">Every planned run has its results.</p>}
        </Block>
        <Block title="Recent activity" actions={w.can('owner') && <Link to={w.url + '/activity'}>Full log</Link>}>
          {o.activity.length ? <ul className="lines">{o.activity.map((e) => <li key={e.id}><span>{e.actor} {sentence(e)}</span><time className="muted" dateTime={e.at}>{moment(e.at)}</time></li>)}</ul> : <p className="muted">Nothing has happened here yet.</p>}
        </Block>
      </div>
    </Page>
  )
}
