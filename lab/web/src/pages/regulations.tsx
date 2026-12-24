import { useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { PlanView } from '../aircraft'
import { api } from '../api'
import { IDS, TITLES, ZONE, ZONES } from '../craft'
import type { Zone } from '../craft'
import type { Impact, SearchHit, Section } from '../api'
import { OwnRequirements } from './trace'
import { Button, Cite, Loading, Page, plural, useWorkspace } from '../ui'

export function Regulations() {
  const w = useWorkspace(), { section } = useParams(), [params] = useSearchParams(), go = useNavigate()
  const term = params.get('q') ?? '', part = params.get('part') ?? '', [draft, setDraft] = useState(term)
  const parts = useQuery({ queryKey: ['parts'], queryFn: () => api<{ part: number; name: string; sections: number }[]>('/regulations/parts'), staleTime: Infinity })
  const direct = draft.trim().match(/^§?\s*(\d+\.\d+[a-z]?)((?:\([^)]+\))*)$/)
  const hits = useQuery({ queryKey: ['search', term, part], queryFn: () => api<SearchHit[]>(`/regulations/search?q=${encodeURIComponent(term)}${part ? '&part=' + part : ''}`), enabled: term.length > 1, staleTime: Infinity })
  const search = (q: string, p: string) => go(`${w.url}/regulations?${new URLSearchParams({ ...(q && { q }), ...(p && { part: p }) })}`)
  useEffect(() => setDraft(term), [term])
  const shown = section ?? hits.data?.[0]?.section
  const total = parts.data?.reduce((n, p) => n + p.sections, 0)
  return (
    <Page title="Regulations" lead={total && `${plural(total, 'section')} of 14 CFR, as amended to 24 July 2026. Appendices are not included.`}>
      <form className="filters" role="search" onSubmit={(e) => { e.preventDefault(); if (direct) go(`${w.url}/regulations/${direct[1]}${direct[2] ? '?p=' + encodeURIComponent(direct[2]) : ''}`); else search(draft.trim(), part) }}>
        <input type="search" className="grow" aria-label="Search the regulations" placeholder="Search by words, or type a paragraph such as 25.1309(b)" value={draft} onChange={(e) => setDraft(e.target.value)} />
        <select aria-label="Part" value={part} onChange={(e) => search(draft.trim(), e.target.value)}><option value="">All parts</option>{parts.data?.map((p) => <option key={p.part} value={p.part}>Part {p.part}: {p.name}</option>)}</select>
        <Button type="submit" kind="main">Search</Button>
      </form>
      <div className={term ? 'reader with-hits' : 'reader'}>
        {term && <nav aria-label="Search results" className="hits">{!hits.data ? <Loading of={hits} /> : !hits.data.length ? <p className="muted">No section contains these words. Try fewer or simpler words.</p> : <ul className="pick">{hits.data.map((h) => <li key={h.section}><Link to={`${w.url}/regulations/${h.section}?${params}`} aria-current={h.section === shown || undefined}><span><b>§ {h.section}</b> {h.title}<small>{h.excerpt}</small></span></Link></li>)}</ul>}</nav>}
        {shown && (section || term) ? <Reader key={shown} id={shown} /> : !term && <Atlas />}
      </div>
    </Page>
  )
}

/** Browse by subject: choose a part of the aircraft, then one of its sections. */
function Atlas() {
  const w = useWorkspace(), go = useNavigate(), [zone, setZone] = useState<Zone>('deck')
  const list = IDS.map((id, i) => [id, TITLES[i], ZONE[i]] as const).filter(([, , z]) => z === zone)
  return (
    <div className="atlas">
      <PlanView zone={zone} onOpen={(id) => go(`${w.url}/regulations/${id}`)} />
      <div><h2>Browse by part of the aircraft</h2>
        <div className="zones" role="group" aria-label="Part of the aircraft">{ZONES.map(([z, name, what]) => <button type="button" key={z} aria-pressed={z === zone} onClick={() => setZone(z)}><b>{name}</b><span>{what}</span></button>)}</div>
        <p className="note">{plural(list.length, 'section')}. Each is a dot on the picture.</p>
        <ul className="pick" key={zone} tabIndex={0} aria-label="Sections">{list.map(([id, title]) => <li key={id}><Link to={`${w.url}/regulations/${id}`}><span><b>§ {id}</b> {title}</span></Link></li>)}</ul>
        <p className="note">To see what a change affects, <Link to={`${w.url}/regulations/25.1309?p=${encodeURIComponent("(b)")}`}>open § 25.1309(b), system safety</Link>.</p></div>
    </div>
  )
}

/** Citations inside the official text become links. */
function linked(text: string, known: Set<string>, base: string): ReactNode[] {
  return text.split(/(\b\d+\.\d+[a-z]?\b)/).map((s, i) => (i % 2 && known.has(s) ? <Link key={i} to={`${base}/${s}`}>{s}</Link> : s))
}

function Reader({ id }: { id: string }) {
  const w = useWorkspace(), [params, setParams] = useSearchParams(), chosen = params.get('p') ?? ''
  const q = useQuery({ queryKey: ['section', id], queryFn: () => api<Section>(`/regulations/sections/${id}`), staleTime: Infinity, retry: false })
  const pick = (p: string) => setParams((x) => { if (p === chosen) x.delete('p'); else x.set('p', p); return x }, { replace: true, preventScrollReset: true })
  // Arriving by citation: bring the cited paragraph into view, once.
  const ready = !!q.data
  useEffect(() => { if (ready && chosen) requestAnimationFrame(() => document.querySelector('.law .changed')?.scrollIntoView({ block: 'center' })) }, [ready])
  if (!q.data) return <Loading of={q} />
  const s = q.data, known = new Set(s.links), base = `${w.url}/regulations`, label = (p: string[]) => p.map((x) => `(${x})`).join('')
  return <>
    <article className="law">
      <p className="muted">Part {s.part}, {s.part_name}</p>
      <h2>§ {s.id} {s.title}</h2>
      {s.paragraphs.map((p, n) => { const l = label(p.path), on = chosen !== '' && l.startsWith(chosen); return (
        <p key={n} className={`in${Math.max(0, p.path.length - 1)} ${on ? 'changed' : ''}`}>{l && <button type="button" aria-pressed={l === chosen} title={`What does a change to ${l} affect?`} onClick={() => pick(l)}>({p.path.at(-1)})</button>} {linked(p.text, known, base)}</p>
      ) })}
    </article>
    <aside className="margin">
      <ImpactPanel citation={id + chosen} whole={!chosen} />
      {s.amendments.length > 0 && <details><summary>{plural(s.amendments.length, 'amendment')}</summary><ul className="lines">{[...s.amendments].reverse().map((a) => <li key={a.number}><span>Amdt. {a.number}</span><span className="muted">{a.date}</span></li>)}</ul></details>}
    </aside>
  </>
}

function ImpactPanel({ citation, whole }: { citation: string; whole: boolean }) {
  const q = useQuery({ queryKey: ['impact', citation], queryFn: () => api<Impact>(`/regulations/impact?citation=${encodeURIComponent(citation)}`), staleTime: Infinity, retry: false })
  if (!q.data) return <Loading of={q} />
  const i = q.data
  const list = (title: string, note: string, rows: { citation: string; title: string; via?: string }[]) => rows.length > 0 && <><h3>{title}</h3><p className="note">{note}</p><ul className="lines">{rows.map((r) => <li key={r.citation}><Cite>{r.citation}</Cite><span>{r.title}{r.via && <span className="muted"> through {r.via}</span>}</span></li>)}</ul></>
  return (
    <section aria-live="polite"><PlanView links lit={{ active: [i.changed], found: [...i.direct, ...i.transitive].map((x) => x.citation) }} /><h2>If {whole ? 'this section' : i.changed} changes</h2>
      <p className="note">{whole ? 'Select a paragraph letter to narrow this down.' : 'The marked text is what changes.'}</p>
      {!i.direct.length && <p>No indexed requirement cites it.</p>}
      <OwnRequirements changed={i.changed.replace('§ ', '')} />
      {list('Directly affected', 'These paragraphs cite it.', i.direct)}{list('Indirectly affected', 'These cite an affected paragraph.', i.transitive)}{list('Worth a look', 'Similar text, no citation. For an engineer to judge.', i.suggested)}
    </section>
  )
}
