import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../api'
import type { Event, Role } from '../api'
import { Block, Button, Confirm, CopyField, day, Dialog, Empty, Loading, moment, Page, Problem, Select, TextField, useAction, useSession, useWorkspace } from '../ui'
import { sentence } from './overview'

const ROLE_OPTIONS: [string, string][] = [['viewer', 'Viewer'], ['researcher', 'Researcher'], ['owner', 'Owner']]
type Member = { id: string; user_id: string; name: string; email: string; role: Role; two_factor: boolean | null }
type Pending = { id: string; email: string; role: Role; expires_at: string }

export function Team() {
  const w = useWorkspace(), { me, refresh } = useSession(), owner = w.can('owner'), [inviting, invite] = useState(false), [remove, setRemove] = useState<Member | null>(null)
  const q = useQuery({ queryKey: [w.id, 'members'], queryFn: () => api<{ members: Member[]; invites: Pending[] }>(w.api + '/members') })
  const role = useAction((x: { id: string; role: string }) => api(`${w.api}/members/${x.id}`, 'PATCH', { role: x.role }), { done: 'Role changed', then: refresh })
  const cancel = useAction((id: string) => api(`${w.api}/invites/${id}`, 'DELETE'), { done: 'Invitation cancelled' })
  return (
    <Page title="Team" lead="Viewers read. Researchers also create experiments, add results and judge answers. Owners also manage people." actions={owner && <Button kind="main" onClick={() => invite(true)}>Invite someone</Button>}>
      {inviting && <Invite onClose={() => invite(false)} />}
      {remove && <Confirm title={`Remove ${remove.name}?`} action="Remove member" onClose={() => setRemove(null)} onConfirm={async () => { await api(`${w.api}/members/${remove.id}`, 'DELETE'); await q.refetch(); refresh() }}><p>They lose access at once and their API tokens stop working. Their experiments and verdicts stay.</p></Confirm>}
      <Problem error={role.error ?? cancel.error} />
      {!q.data ? <Loading of={q} /> : <>
        <div className="scroll"><table><thead><tr><th>Name</th><th>Email</th><th>Role</th>{owner && <th>Two-factor</th>}{owner && <th><span className="sr">Actions</span></th>}</tr></thead><tbody>{q.data.members.map((m) => (
          <tr key={m.id}><td>{m.name}{m.user_id === me.user.id && ' (you)'}</td><td>{m.email}</td><td>{owner ? <select aria-label={`Role of ${m.name}`} value={m.role} disabled={role.isPending} onChange={(e) => role.mutate({ id: m.id, role: e.target.value })}>{ROLE_OPTIONS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select> : ROLE_OPTIONS.find(([v]) => v === m.role)![1]}</td>{owner && <td>{m.two_factor ? 'On' : <span className="wait">Off</span>}</td>}{owner && <td className="r"><Button kind="quiet" aria-label={`Remove ${m.name}`} onClick={() => setRemove(m)}>Remove</Button></td>}</tr>
        ))}</tbody></table></div>
        {q.data.invites.length > 0 && <Block title="Pending invitations"><ul className="lines">{q.data.invites.map((i) => <li key={i.id}><span>{i.email}, {i.role}</span><span className="muted">Expires {day(i.expires_at)}</span><Button kind="quiet" aria-label={`Cancel the invitation of ${i.email}`} onClick={() => cancel.mutate(i.id)}>Cancel</Button></li>)}</ul></Block>}
      </>}
    </Page>
  )
}
function Invite({ onClose }: { onClose: () => void }) {
  const w = useWorkspace(), [email, setEmail] = useState(''), [role, setRole] = useState('researcher')
  const m = useAction(() => api<{ link: string; expires_at: string }>(w.api + '/invites', 'POST', { email, role }))
  return (
    <Dialog title="Invite someone" onClose={onClose}>{m.data ? <div className="stack"><p>Send this link to {email}. It works once and expires on {day(m.data.expires_at)}. It is shown only now.</p><CopyField label="Invitation link" value={m.data.link} /><div className="actions"><Button kind="main" onClick={onClose}>Done</Button></div></div> : (
      <form className="stack" onSubmit={(e) => { e.preventDefault(); m.mutate() }}><TextField label="Email" type="email" required value={email} onChange={setEmail} /><Select label="Role" value={role} onChange={setRole} options={ROLE_OPTIONS} /><Problem error={m.error} /><div className="actions"><Button type="submit" kind="main" busy={m.isPending}>Create invitation link</Button><Button onClick={onClose}>Cancel</Button></div></form>
    )}</Dialog>
  )
}

type Token = { id: string; name: string; prefix: string; created_by: string; expires_at: string; last_used_at: string | null }
export function Tokens() {
  const w = useWorkspace(), [creating, create] = useState(false), [revoke, setRevoke] = useState<Token | null>(null)
  const q = useQuery({ queryKey: [w.id, 'tokens'], queryFn: () => api<Token[]>(w.api + '/tokens') }), button = <Button kind="main" onClick={() => create(true)}>New API token</Button>
  return (
    <Page title="API tokens" lead="A token lets a notebook add results to this workspace. It cannot read or change anything else." actions={button}>
      {creating && <NewToken onClose={() => create(false)} />}
      {revoke && <Confirm title={`Revoke ${revoke.name}?`} action="Revoke token" onClose={() => setRevoke(null)} onConfirm={async () => { await api(`${w.api}/tokens/${revoke.id}`, 'DELETE'); await q.refetch() }}><p>Notebooks that use it can no longer add results.</p></Confirm>}
      {!q.data ? <Loading of={q} /> : !q.data.length ? <Empty title="No token yet" action={button}>Create one when you want Kaggle to send results by itself.</Empty> : (
        <div className="scroll"><table><thead><tr><th>Name</th><th>Starts with</th><th>Created by</th><th>Last used</th><th>Expires</th><th><span className="sr">Actions</span></th></tr></thead><tbody>{q.data.map((t) => (
          <tr key={t.id}><td>{t.name}</td><td><code>{t.prefix}</code></td><td>{t.created_by}</td><td>{t.last_used_at ? moment(t.last_used_at) : 'Never'}</td><td>{new Date(t.expires_at) < new Date() ? <span className="wait">Expired</span> : day(t.expires_at)}</td><td className="r"><Button kind="quiet" aria-label={`Revoke ${t.name}`} onClick={() => setRevoke(t)}>Revoke</Button></td></tr>
        ))}</tbody></table></div>)}
    </Page>
  )
}
function NewToken({ onClose }: { onClose: () => void }) {
  const w = useWorkspace(), [name, setName] = useState(''), [days, setDays] = useState('30')
  const m = useAction(() => api<{ token: string }>(w.api + '/tokens', 'POST', { name, days: Number(days) }))
  return (
    <Dialog title="New API token" onClose={onClose}>{m.data ? <div className="stack"><p>Copy the token now. It is not stored and cannot be shown again. In Kaggle, save it as a secret named LAB_TOKEN, never in the notebook text.</p><CopyField label="API token" value={m.data.token} /><div className="actions"><Button kind="main" onClick={onClose}>Done</Button></div></div> : (
      <form className="stack" onSubmit={(e) => { e.preventDefault(); m.mutate() }}><TextField label="Name" required maxLength={100} placeholder="Kaggle notebook" value={name} onChange={setName} /><Select label="Valid for" value={days} onChange={setDays} options={[['7', '7 days'], ['30', '30 days'], ['90', '90 days'], ['365', '1 year']]} /><Problem error={m.error} /><div className="actions"><Button type="submit" kind="main" busy={m.isPending}>Create token</Button><Button onClick={onClose}>Cancel</Button></div></form>
    )}</Dialog>
  )
}

export function Activity() {
  const w = useWorkspace(), [stack, setStack] = useState<number[]>([]), before = stack.at(-1)
  const q = useQuery({ queryKey: [w.id, 'activity', before], queryFn: () => api<{ events: Event[]; more: boolean }>(`${w.api}/activity${before ? '?before=' + before : ''}`) })
  return (
    <Page title="Activity log" lead="Who changed what, when, and from which network address. Entries cannot be edited here.">
      {!q.data ? <Loading of={q} /> : <><div className="scroll"><table><thead><tr><th>When</th><th>Who</th><th>What</th><th>Address</th></tr></thead><tbody>{q.data.events.map((e) => <tr key={e.id}><td className="nowrap">{moment(e.at)}</td><td>{e.actor}</td><td>{sentence(e)}</td><td className="muted">{e.address}</td></tr>)}</tbody></table></div>
        <div className="actions">{stack.length > 0 && <Button onClick={() => setStack(stack.slice(0, -1))}>Newer</Button>}{q.data.more && <Button onClick={() => setStack([...stack, q.data.events.at(-1)!.id])}>Older</Button>}</div></>}
    </Page>
  )
}
