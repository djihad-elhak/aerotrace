import { useMutation, useQueryClient } from '@tanstack/react-query'
import { X } from 'lucide-react'
import { createContext, useContext, useEffect, useId, useRef, useState } from 'react'
import type { ComponentProps, ReactNode } from 'react'
import { Link, useParams } from 'react-router'
import type { Me, Outcome, Role, Workspace } from './api'

// --- session and workspace -----------------------------------------------------------------
export const Session = createContext<{ me: Me; refresh: () => void }>(null!)
export const useSession = () => useContext(Session)
const RANK: Role[] = ['viewer', 'researcher', 'owner']
export function useWorkspace(): Workspace & { api: string; url: string; can: (r: Role) => boolean } {
  const { ws } = useParams(), { me } = useSession()
  const w = me.workspaces.find((x) => x.id === ws)!
  return { ...w, api: `/workspaces/${w.id}`, url: `/w/${w.id}`, can: (r) => RANK.indexOf(w.role) >= RANK.indexOf(r) }
}

// --- words ---------------------------------------------------------------------------------
const SYSTEMS: Record<string, string> = {
  closed_book: 'LLM alone', naive_rag: 'Plain RAG', extractive: 'Best passage, no LLM', aerotrace: 'AeroTrace', 'aerotrace-v2': 'AeroTrace, corrected', 'aerotrace+source': 'AeroTrace with source',
}
export const systemName = (s: string) => SYSTEMS[s] ?? s
export const KNOWN_SYSTEMS = Object.keys(SYSTEMS).filter((s) => s !== 'aerotrace-v2')
const plain = (m: string) => m.split('/').at(-1)!.toLowerCase().replace(/[^a-z0-9.]/g, '')
/** Which model really produced the results? The file decides, not the plan. */
export function modelStory(planned: string, runs: { reported_model: string | null }[]) {
  const reported = [...new Set(runs.map((r) => r.reported_model).filter((m): m is string => !!m))]
  return { name: reported.join(', ') || planned, differs: reported.filter((m) => plain(m) !== plain(planned)) }
}
export const ModelCaution = ({ planned, runs }: { planned: string; runs: { reported_model: string | null }[] }) => {
  const { differs } = modelStory(planned, runs)
  return differs.length ? <p className="caution">The results file names the model {differs.join(', ')}, but the experiment planned {planned}. If these are not the same model, do not use these results as evidence about {planned}.</p> : null
}
export const percent = (x: number) => `${Math.round(x * 100)}%`
export const seconds = (ms: number | null) => (ms === null ? 'Not measured' : ms < 950 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`)
export const day = (s: string) => new Date(s).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
export const moment = (s: string) => new Date(s).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
export const plural = (n: number, one: string, many = one + 's') => `${n.toLocaleString('en')} ${n === 1 ? one : many}`

export const OUTCOMES: Record<Outcome, { label: string; good: boolean }> = {
  correct: { label: 'Correct', good: true }, wrong: { label: 'Wrong', good: false }, missed: { label: 'No answer', good: false },
  refused: { label: 'Rightly refused', good: true }, false_answer: { label: 'Should have refused', good: false },
}
/** Shape and colour both carry the meaning, so the mark also works without colour. */
export function Mark({ outcome, text = false }: { outcome: Outcome; text?: boolean }) {
  const { label } = OUTCOMES[outcome]
  return (
    <span className={`mark ${outcome}`}>
      <svg viewBox="0 0 16 16" width="14" height="14" role={text ? undefined : 'img'} aria-label={text ? undefined : label} aria-hidden={text || undefined}>
        {!text && <title>{label}</title>}
        {outcome === 'correct' && <circle cx="8" cy="8" r="6" className="fill" />}
        {outcome === 'refused' && <><circle cx="8" cy="8" r="5.5" className="stroke" /><path d="M4.5 8h7" className="stroke" /></>}
        {outcome === 'missed' && <circle cx="8" cy="8" r="5.5" className="stroke" />}
        {(outcome === 'wrong' || outcome === 'false_answer') && <path d="M3.5 3.5l9 9M12.5 3.5l-9 9" className="stroke thick" />}
      </svg>
      {text && label}
    </span>
  )
}

// --- controls ------------------------------------------------------------------------------
type ButtonProps = ComponentProps<'button'> & { kind?: 'main' | 'plain' | 'quiet' | 'danger'; busy?: boolean }
export function Button({ kind = 'plain', busy, className = '', children, ...p }: ButtonProps) {
  return <button type="button" {...p} disabled={p.disabled || busy} aria-busy={busy || undefined} className={`btn ${kind} ${className}`}>{children}</button>
}
export const ButtonLink = ({ kind = 'plain', ...p }: ComponentProps<typeof Link> & { kind?: string }) => <Link {...p} className={`btn ${kind}`} />

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: (id: string, hintId?: string) => ReactNode }) {
  const id = useId()
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {hint && <p className="hint" id={id + 'h'}>{hint}</p>}
      {children(id, hint ? id + 'h' : undefined)}
    </div>
  )
}
export function TextField({ label, hint, value, onChange, ...p }: { label: string; hint?: ReactNode; value: string; onChange: (v: string) => void } & Omit<ComponentProps<'input'>, 'onChange' | 'value'>) {
  return <Field label={label} hint={hint}>{(id, h) => <input id={id} aria-describedby={h} value={value} onChange={(e) => onChange(e.target.value)} {...p} />}</Field>
}
export function TextArea({ label, hint, value, onChange, ...p }: { label: string; hint?: ReactNode; value: string; onChange: (v: string) => void } & Omit<ComponentProps<'textarea'>, 'onChange' | 'value'>) {
  return <Field label={label} hint={hint}>{(id, h) => <textarea id={id} aria-describedby={h} rows={4} value={value} onChange={(e) => onChange(e.target.value)} {...p} />}</Field>
}
export function Select({ label, hint, value, onChange, options, disabled }: { label: string; hint?: ReactNode; value: string; onChange: (v: string) => void; options: [string, string][]; disabled?: boolean }) {
  return (
    <Field label={label} hint={hint}>{(id, h) => (
      <select id={id} aria-describedby={h} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
        {options.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
      </select>
    )}</Field>
  )
}
export function Choice<T extends string>({ label, value, onChange, options }: { label: string; value: T; onChange: (v: T) => void; options: [T, ReactNode][] }) {
  return (
    <div className="choice" role="group" aria-label={label}>
      {options.map(([v, t]) => <button type="button" key={v} aria-pressed={v === value} onClick={() => onChange(v)}>{t}</button>)}
    </div>
  )
}

/** Built on the native dialog element: focus stays inside, Escape closes, focus returns. */
export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null), id = useId()
  useEffect(() => { ref.current?.showModal() }, [])
  return (
    <dialog ref={ref} className={wide ? 'wide' : ''} aria-labelledby={id} onClose={onClose} onCancel={onClose}>
      <header><h2 id={id}>{title}</h2><Button kind="quiet" aria-label="Close" onClick={onClose}><X size={18} /></Button></header>
      {children}
    </dialog>
  )
}
export function Confirm({ title, children, action, onConfirm, onClose }: { title: string; children: ReactNode; action: string; onConfirm: () => Promise<unknown>; onClose: () => void }) {
  const m = useMutation({ mutationFn: onConfirm, onSuccess: onClose })
  return (
    <Dialog title={title} onClose={onClose}>
      <div className="stack">{children}<Problem error={m.error} />
        <div className="actions"><Button kind="danger" busy={m.isPending} onClick={() => m.mutate()}>{action}</Button><Button onClick={onClose}>Keep it</Button></div>
      </div>
    </Dialog>
  )
}

export function CopyField({ value, label }: { value: string; label: string }) {
  const [done, set] = useState(false), ref = useRef<HTMLInputElement>(null)
  return (
    <div className="copy">
      <input ref={ref} readOnly value={value} aria-label={label} onFocus={(e) => e.target.select()} />
      <Button onClick={async () => { try { await navigator.clipboard.writeText(value); set(true) } catch { ref.current?.select() } }}>{done ? 'Copied' : 'Copy'}</Button>
    </div>
  )
}

// --- states --------------------------------------------------------------------------------
export const Problem = ({ error }: { error: unknown }) => (error ? <p className="problem" role="alert">{(error as Error).message}</p> : null)
export function Loading({ of }: { of: { isPending: boolean; error: unknown } }) {
  if (of.error) return <Problem error={of.error} />
  return <p className="loading" role="status">Loading</p>
}
export const Empty = ({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) => (
  <div className="empty"><h2>{title}</h2><p>{children}</p>{action}</div>
)

const Toasts = createContext<(m: string) => void>(() => {})
export const useToast = () => useContext(Toasts)
export function ToastProvider({ children }: { children: ReactNode }) {
  const [m, set] = useState<{ text: string; n: number } | null>(null)
  useEffect(() => { if (!m) return; const t = setTimeout(() => set(null), 4500); return () => clearTimeout(t) }, [m])
  return <Toasts.Provider value={(text) => set({ text, n: Date.now() })}>{children}<div className="toasts" role="status">{m && <p key={m.n}>{m.text}</p>}</div></Toasts.Provider>
}
/** A write, then a refresh of what is on screen, then a word of confirmation. */
export function useAction<A = void, R = unknown>(f: (a: A) => Promise<R>, opts: { done?: string; then?: (r: R) => void } = {}) {
  const qc = useQueryClient(), toast = useToast()
  return useMutation({
    mutationFn: f,
    onSuccess: async (r) => { await qc.invalidateQueries(); if (opts.done) toast(opts.done); opts.then?.(r) },
  })
}

// --- page frame ----------------------------------------------------------------------------
export function Page({ title, back, lead, actions, children }: { title: string; back?: [string, string]; lead?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null)
  useEffect(() => { document.title = `${title} | AeroTrace Lab` }, [title])
  useEffect(() => { ref.current?.focus({ preventScroll: true }) }, [])
  return (
    <>
      <header className="page-head">
        <div>
          {back && <Link to={back[0]} className="back">{back[1]}</Link>}
          <h1 ref={ref} tabIndex={-1}>{title}</h1>
          {lead && <p className="lead">{lead}</p>}
        </div>
        {actions && <div className="actions">{actions}</div>}
      </header>
      {children}
    </>
  )
}
export const Block = ({ title, note, actions, children }: { title: string; note?: ReactNode; actions?: ReactNode; children: ReactNode }) => (
  <section className="block"><div className="block-head"><h2>{title}</h2>{actions}</div>{note && <p className="note">{note}</p>}{children}</section>
)
/** A citation: a page of a private document, or a paragraph of the regulations. */
export function Source({ citation, document: d }: { citation: string; document?: { id: string; page: number } | null }) {
  const w = useWorkspace()
  return d ? <Link className="cite" to={`${w.url}/documents/${d.id}?page=${d.page}`}>{citation}</Link> : <Cite>{citation}</Cite>
}
/** "25.1309(b)" inside any text becomes a link to the regulation reader. */
export function Cite({ children }: { children: string }) {
  const w = useWorkspace(), m = children.match(/(\d+\.\d+[a-z]?)(.*)/)
  return m ? <Link className="cite" to={`${w.url}/regulations/${m[1]}${m[2] ? `?p=${encodeURIComponent(m[2])}` : ''}`}>{children.startsWith('§') ? children : `§ ${children}`}</Link> : <>{children}</>
}
