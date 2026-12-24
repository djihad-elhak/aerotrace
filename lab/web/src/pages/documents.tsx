import { useQuery } from '@tanstack/react-query'
import { FileText, Upload } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router'
import { Link } from 'react-router'
import { api, ApiError } from '../api'
import type { Me } from '../api'
import { Block, Button, Confirm, day, Dialog, Empty, Loading, Page, plural, Problem, useAction, useSession, useToast, useWorkspace } from '../ui'

export type Doc = { id: string; name: string; pages: number; empty_pages: number[]; created_at: string; created_by: string; mine: boolean; everyone: boolean }
type Detail = Doc & { passages: { page: number; heading: string; text: string }[]; readers?: string[] }
type Hidden = { id: string; label: string; pages: number; created_by: string; created_at: string }

export function useDocuments() {
  const w = useWorkspace()
  return useQuery({ queryKey: [w.id, 'documents'], queryFn: () => api<{ documents: Doc[]; max_mb: number; max_pages: number }>(w.api + '/documents') })
}
const seenBy = (d: Doc) => (d.everyone ? 'Everyone in the workspace' : d.mine ? 'Only people you choose' : 'Shared with you')

export function Documents() {
  const w = useWorkspace(), { me } = useSession(), go = useNavigate(), toast = useToast(), q = useDocuments(), file = useRef<HTMLInputElement>(null), [remove, setRemove] = useState<{ id: string; name: string } | null>(null)
  const hidden = useQuery({ queryKey: [w.id, 'documents', 'hidden'], queryFn: () => api<Hidden[]>(w.api + '/documents/hidden'), enabled: w.can('owner') && !me.demo })
  const add = useAction((f: File) => {
    if (q.data && f.size > q.data.max_mb * 1024 * 1024) throw new ApiError(`The file is larger than ${q.data.max_mb} MB.`, 413)
    return api<Doc>(w.api + '/documents', 'POST', f, { 'Content-Type': 'application/pdf', 'X-Document-Name': encodeURIComponent(f.name.slice(0, 150)) })
  }, { then: (d) => { toast('Added. Only you can read it.'); go(`${w.url}/documents/${d.id}`) } })
  const may = w.can('researcher') && !me.demo
  const button = may && <><input ref={file} type="file" accept="application/pdf,.pdf" className="sr" tabIndex={-1} aria-label="PDF file" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) add.mutate(f) }} /><Button kind="main" busy={add.isPending} onClick={() => file.current?.click()}><Upload size={17} aria-hidden="true" />{add.isPending ? 'Reading the file' : 'Add a PDF'}</Button></>
  return (
    <Page title="Documents" lead="Specifications, test reports and procedures. Ask searches the ones that you may read, and nothing else." actions={button}>
      {remove && <Remove d={remove} onClose={() => setRemove(null)} />}
      <Problem error={add.error} />
      {me.demo && <p className="caution">These two documents are invented. In this public demo nobody can add files.</p>}
      {!q.data ? <Loading of={q} /> : !q.data.documents.length ? <Empty title="No document yet" action={button}>{may ? `Add a PDF of up to ${q.data.max_pages} pages with selectable text. Only you can read it until you share it.` : 'No document is shared with you.'}</Empty> : (
        <ul className="files">{q.data.documents.map((d) => (
          <li key={d.id}><FileText size={22} aria-hidden="true" /><div><Link to={`${w.url}/documents/${d.id}`}>{d.name}</Link><p className="note">{plural(d.pages, 'page')}, added by {d.mine ? 'you' : d.created_by} on {day(d.created_at)}</p></div><span className="who">{seenBy(d)}</span>{(d.mine || w.can('owner')) && !me.demo && <Button kind="quiet" aria-label={`Delete ${d.name}`} onClick={() => setRemove(d)}>Delete</Button>}</li>
        ))}</ul>)}
      {!!hidden.data?.length && <Block title="Private documents of other people" note="As an owner you can delete them to free space. You cannot see their name or read them."><ul className="lines">{hidden.data.map((d) => <li key={d.id}><span>{d.label}, {plural(d.pages, 'page')}</span><span className="muted">{d.created_by}, {day(d.created_at)}</span><Button kind="quiet" aria-label={`Delete ${d.label}`} onClick={() => setRemove({ id: d.id, name: d.label })}>Delete</Button></li>)}</ul></Block>}
    </Page>
  )
}

function Remove({ d, onClose, then }: { d: { id: string; name: string }; onClose: () => void; then?: () => void }) {
  const w = useWorkspace(), x = useAction(() => api(`${w.api}/documents/${d.id}`, 'DELETE'), { done: 'Document deleted', then: () => { onClose(); then?.() } })
  return <Confirm title={`Delete ${d.name}?`} action="Delete document" onClose={onClose} onConfirm={() => x.mutateAsync()}><p>Its text is erased for everyone who could read it. This cannot be undone.</p></Confirm>
}

export function DocumentPage() {
  const w = useWorkspace(), { me } = useSession(), go = useNavigate(), { id } = useParams(), [search] = useSearchParams(), page = Number(search.get('page')) || 0, [open, setOpen] = useState<'share' | 'delete' | null>(null)
  const q = useQuery({ queryKey: [w.id, 'documents', id], queryFn: () => api<Detail>(`${w.api}/documents/${id}`) }), d = q.data
  useEffect(() => { if (d && page) document.getElementById(`page-${page}`)?.scrollIntoView({ block: 'start' }) }, [d, page])
  const back: [string, string] = [w.url + '/documents', 'Documents']
  if (!d) return <Page title="Document" back={back}><Loading of={q} /></Page>
  const pages = [...new Set(d.passages.map((p) => p.page))]
  return (
    <Page title={d.name} back={back} lead={`${plural(d.pages, 'page')}. Readers: ${seenBy(d).toLowerCase()}.`} actions={!me.demo && <>{d.mine && <Button kind="main" onClick={() => setOpen('share')}>Choose who reads it</Button>}{(d.mine || w.can('owner')) && <Button onClick={() => setOpen('delete')}>Delete</Button>}</>}>
      {open === 'share' && <Share d={d} me={me} onClose={() => setOpen(null)} />}
      {open === 'delete' && <Remove d={d} onClose={() => setOpen(null)} then={() => go(w.url + '/documents')} />}
      {d.empty_pages.length > 0 && <p className="caution">No text was found on {d.empty_pages.length === 1 ? 'page' : 'pages'} {d.empty_pages.join(', ')}. {d.empty_pages.length === 1 ? 'It is' : 'They are'} not searched.</p>}
      <p className="note">This is the text that is searched. Pictures and table layout are not kept, and neither is the PDF file.</p>
      <div className="paper">{pages.map((n) => (
        <section key={n} id={`page-${n}`} aria-labelledby={`t${n}`} className={n === page ? 'cited' : ''}><h2 id={`t${n}`}>Page {n}</h2>
          {d.passages.filter((p) => p.page === n).map((p, i, all) => <div key={i}>{p.heading && p.heading !== all[i - 1]?.heading && <h3>{p.heading}</h3>}<p>{p.text}</p></div>)}</section>
      ))}</div>
    </Page>
  )
}

function Share({ d, me, onClose }: { d: Detail; me: Me; onClose: () => void }) {
  const w = useWorkspace(), [everyone, setEveryone] = useState(d.everyone), [chosen, choose] = useState(new Set(d.readers))
  const team = useQuery({ queryKey: [w.id, 'members'], queryFn: () => api<{ members: { user_id: string; name: string; email: string }[] }>(w.api + '/members') })
  const people = team.data?.members.filter((m) => m.user_id !== me.user.id)
  const save = useAction(() => api(`${w.api}/documents/${d.id}/access`, 'PUT', { everyone, readers: people!.map((m) => m.user_id).filter((x) => chosen.has(x)) }), { done: 'Readers changed', then: onClose })
  return (
    <Dialog title="Who can read this document?" onClose={onClose}>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
        <label className="tick"><input type="radio" name="who" checked={!everyone} onChange={() => setEveryone(false)} />You and the people chosen below</label>
        {!everyone && (!people ? <Loading of={team} /> : !people.length ? <p className="note">You are alone in this workspace.</p> : <div className="people" role="group" aria-label="People">{people.map((m) => <label key={m.user_id} className="tick"><input type="checkbox" checked={chosen.has(m.user_id)} onChange={(e) => { const s = new Set(chosen); if (e.target.checked) s.add(m.user_id); else s.delete(m.user_id); choose(s) }} /><span>{m.name} <span className="muted">{m.email}</span></span></label>)}</div>)}
        <label className="tick"><input type="radio" name="who" checked={everyone} onChange={() => setEveryone(true)} />Everyone in this workspace, now and later</label>
        <Problem error={save.error} />
        <div className="actions"><Button type="submit" kind="main" busy={save.isPending} disabled={!people}>Save</Button><Button onClick={onClose}>Cancel</Button></div>
      </form>
    </Dialog>
  )
}
