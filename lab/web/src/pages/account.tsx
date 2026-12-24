import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../api'
import { Block, Button, CopyField, Dialog, Loading, moment, Page, Problem, TextField, useAction, useSession } from '../ui'

export function Account() {
  const { me } = useSession(), [current, setCurrent] = useState(''), [next, setNext] = useState('')
  const q = useQuery({ queryKey: ['sessions'], queryFn: () => api<{ id: string; current: boolean; address: string; last_seen_at: string; device: string }[]>('/auth/sessions') })
  const change = useAction(() => api('/auth/password', 'POST', { current, new: next }), { done: 'Password changed. Other devices were signed out.', then: () => { setCurrent(''); setNext('') } })
  const end = useAction((id: string) => api('/auth/sessions/' + id, 'DELETE'), { done: 'Device signed out' })
  return (
    <Page title="Your account" lead={me.user.email}>
      <Block title="Change password"><form className="stack narrow" onSubmit={(e) => { e.preventDefault(); change.mutate() }}>
        <TextField label="Current password" type="password" autoComplete="current-password" required value={current} onChange={setCurrent} />
        <TextField label="New password" hint="At least 12 characters." type="password" autoComplete="new-password" required minLength={12} value={next} onChange={setNext} />
        <Problem error={change.error} /><div className="actions"><Button type="submit" kind="main" busy={change.isPending}>Change password</Button></div>
      </form></Block>
      <TwoFactor />
      <Block title="Signed-in devices" note="Sign out any device you do not recognise, then change your password.">
        {!q.data ? <Loading of={q} /> : <ul className="lines">{q.data.map((s) => <li key={s.id}><span>{s.device}{s.current && ' (this device)'}</span><span className="muted">{s.address}, last used {moment(s.last_seen_at)}</span>{!s.current && <Button kind="quiet" onClick={() => end.mutate(s.id)}>Sign out</Button>}</li>)}</ul>}
      </Block>
    </Page>
  )
}

function TwoFactor() {
  const { me, refresh } = useSession(), on = me.user.two_factor, [open, setOpen] = useState(false)
  return (
    <Block title="Two-factor login" note={on ? 'On. Signing in needs your password and a code from your phone.' : 'Off. Turn it on so that a stolen password is not enough to enter your account.'}>
      <Button kind={on ? 'plain' : 'main'} onClick={() => setOpen(true)}>{on ? 'Turn off' : 'Turn on two-factor login'}</Button>
      {open && (on ? <TurnOff onClose={() => setOpen(false)} /> : <TurnOn onClose={() => { setOpen(false); refresh() }} />)}
    </Block>
  )
}

function TurnOn({ onClose }: { onClose: () => void }) {
  const [password, setPassword] = useState(''), [code, setCode] = useState('')
  const [setup, setSetup] = useState<{ secret: string; qr: string } | null>(null), [codes, setCodes] = useState<string[] | null>(null)
  const start = useAction(() => api<{ secret: string; qr: string }>('/auth/two-factor/setup', 'POST', { password }), { then: setSetup })
  const enable = useMutation({ mutationFn: () => api<{ recovery_codes: string[] }>('/auth/two-factor/enable', 'POST', { code }), onSuccess: (r) => setCodes(r.recovery_codes) })
  return (
    <Dialog title={codes ? 'Save your recovery codes' : 'Turn on two-factor login'} onClose={onClose}>
      {codes ? <div className="stack"><p>Two-factor login is on. If you lose your phone, each of these codes lets you in once. They are shown only now.</p><ul className="codes">{codes.map((c) => <li key={c}>{c}</li>)}</ul><CopyField label="All recovery codes" value={codes.join(' ')} /><div className="actions"><Button kind="main" onClick={onClose}>I saved them</Button></div></div>
        : setup ? <form className="stack" onSubmit={(e) => { e.preventDefault(); enable.mutate() }}><p>Scan this with an authenticator app, or type the key by hand.</p><img className="qr" src={setup.qr} alt="QR code for your authenticator app" /><code className="secret">{setup.secret}</code>
          <TextField label="Code shown by the app" inputMode="numeric" autoComplete="one-time-code" required maxLength={6} pattern="[0-9]{6}" value={code} onChange={setCode} /><Problem error={enable.error} /><div className="actions"><Button type="submit" kind="main" busy={enable.isPending}>Turn on</Button></div></form>
        : <form className="stack" onSubmit={(e) => { e.preventDefault(); start.mutate() }}><TextField label="Confirm your password" type="password" autoComplete="current-password" required value={password} onChange={setPassword} /><Problem error={start.error} /><div className="actions"><Button type="submit" kind="main" busy={start.isPending}>Continue</Button><Button onClick={onClose}>Cancel</Button></div></form>}
    </Dialog>
  )
}

function TurnOff({ onClose }: { onClose: () => void }) {
  const { refresh } = useSession(), [password, setPassword] = useState(''), [code, setCode] = useState('')
  const m = useAction(() => api('/auth/two-factor/disable', 'POST', { password, code }), { done: 'Two-factor login is off', then: () => { onClose(); refresh() } })
  return (
    <Dialog title="Turn off two-factor login" onClose={onClose}><form className="stack" onSubmit={(e) => { e.preventDefault(); m.mutate() }}>
      <TextField label="Password" type="password" autoComplete="current-password" required value={password} onChange={setPassword} />
      <TextField label="Code" hint="From your app, or a recovery code." autoComplete="one-time-code" required maxLength={40} value={code} onChange={setCode} />
      <Problem error={m.error} /><div className="actions"><Button type="submit" kind="danger" busy={m.isPending}>Turn off</Button><Button onClick={onClose}>Keep it on</Button></div>
    </form></Dialog>
  )
}
