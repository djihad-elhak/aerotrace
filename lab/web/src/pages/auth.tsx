import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Link, useNavigate } from 'react-router'
import { Dawn } from '../aircraft'
import { api } from '../api'
import { Logo } from '../logo'
import type { Me, Role } from '../api'
import { Button, Problem, TextField } from '../ui'

function Frame({ children }: { children: ReactNode }) {
  return (
    <div className="gate">
      <main><Link to="/" className="brand"><Logo />AeroTrace</Link>{children}</main>
      <aside><Dawn /></aside>
    </div>
  )
}

export function SignIn({ onDone }: { onDone: (m: Me) => void }) {
  const [email, setEmail] = useState(''), [password, setPassword] = useState(''), [code, setCode] = useState(''), [asked, ask] = useState(false)
  const m = useMutation({ mutationFn: () => api<Me | { needs_code: true }>('/auth/login', 'POST', { email, password, code }), onSuccess: (r) => ('needs_code' in r ? ask(true) : onDone(r)) })
  useEffect(() => { document.title = 'Sign in | AeroTrace Lab' }, [])
  return (
    <Frame>
      <h1>Sign in</h1>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); m.mutate() }}>
        {asked ? <TextField key="code" label="Code" hint="From your authenticator app, or one of your recovery codes." autoComplete="one-time-code" autoFocus required maxLength={40} value={code} onChange={setCode} /> : <>
          <TextField label="Email" type="email" autoComplete="username" required autoFocus value={email} onChange={setEmail} />
          <TextField label="Password" type="password" autoComplete="current-password" required value={password} onChange={setPassword} /></>}
        <Problem error={m.error} />
        <div className="actions"><Button type="submit" kind="main" busy={m.isPending}>Sign in</Button>{asked && <Button onClick={() => { ask(false); setCode(''); setPassword(''); m.reset() }}>Start again</Button>}</div>
      </form>
      <p className="note">Accounts are by invitation. Ask a workspace owner for a link.</p>
    </Frame>
  )
}

export function AcceptInvite({ onDone }: { onDone: (m: Me) => void }) {
  const [token] = useState(() => location.hash.slice(1)), go = useNavigate()
  const [name, setName] = useState(''), [password, setPassword] = useState(''), [code, setCode] = useState('')
  useEffect(() => { document.title = 'Join | AeroTrace Lab'; history.replaceState(null, '', '/invite') }, []) // keep the secret out of the history
  const q = useQuery({ queryKey: ['invite'], queryFn: () => api<{ email: string; workspace: string; role: Role; has_account: boolean; needs_code: boolean }>('/auth/invite', 'POST', { token }), retry: false, enabled: token.length > 20, staleTime: Infinity })
  const m = useMutation({ mutationFn: () => api<Me>('/auth/accept', 'POST', { token, name: name || 'Member', password, code }), onSuccess: (me) => { onDone(me); go('/') } })
  const i = q.data
  return (
    <Frame>
      <h1>{i ? `Join ${i.workspace}` : 'Invitation'}</h1>
      {token.length <= 20 ? <p>This link is incomplete. Open the full link you received.</p> : q.error ? <Problem error={q.error} /> : i && (
        <form className="stack" onSubmit={(e) => { e.preventDefault(); m.mutate() }}>
          <p>You will join as a {i.role} with {i.email}.</p>
          {!i.has_account && <TextField label="Your name" autoComplete="name" required maxLength={100} value={name} onChange={setName} />}
          <TextField label={i.has_account ? 'Password of your account' : 'Choose a password'} hint={i.has_account ? undefined : 'At least 12 characters. A few unrelated words work well.'} type="password" autoComplete={i.has_account ? 'current-password' : 'new-password'} required value={password} onChange={setPassword} />
          {i.needs_code && <TextField label="Code from your authenticator app" autoComplete="one-time-code" required maxLength={40} value={code} onChange={setCode} />}
          <Problem error={m.error} />
          <Button type="submit" kind="main" busy={m.isPending}>Join workspace</Button>
        </form>
      )}
    </Frame>
  )
}
