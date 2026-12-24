import { useMemo, useState } from 'react'
import { AT, IDS, LINKS, POINTS, sectionOf, TITLES, ZONE } from './craft'
import type { Zone } from './craft'
import small from './img/dawn-small.webp'
import large from './img/dawn.webp'
import top from './img/plan.webp'

export type Lit = { found?: string[]; active?: string[]; kept?: string[]; removed?: string[] }

/** The photograph behind the first screens. Decoration, so it has no text alternative. */
export const Dawn = () => <img className="dawn" src={large} srcSet={`${small} 1500w, ${large} 2720w`} sizes="(max-width: 860px) 250vw, 100vw" width={2720} height={1536} alt="" fetchPriority="high" />

/** The aircraft from above, as a map of the rules: each section has a place that follows its subject.
    Everything it shows is also written beside it, so screen readers skip it. */
export function PlanView({ lit = {}, zone, links = false, onOpen, className = '' }: { lit?: Lit; zone?: Zone | null; links?: boolean; onOpen?: (id: string) => void; className?: string }) {
  const [over, setOver] = useState<number | null>(null)
  const marks = useMemo(() => {
    const m = new Map<number, string>()
    if (zone) ZONE.forEach((z, i) => { if (z === zone) m.set(i, 'place') })
    for (const [list, k] of [[lit.found, 'found'], [lit.kept, 'kept'], [lit.removed, 'gone'], [lit.active, 'here']] as const) for (const c of list ?? []) { const i = AT.get(sectionOf(c)); if (i !== undefined) m.set(i, k) }
    return m
  }, [lit, zone])
  const lines = useMemo(() => (links && !zone ? LINKS.filter(([a, b]) => marks.has(a) && marks.has(b)) : []), [marks, links, zone])
  return (
    <div className={`plan-view ${className}`} aria-hidden="true"><div>
      <img src={top} width={1200} height={1200} alt="" loading="lazy" />
      <svg viewBox="0 0 100 100">
        {lines.map(([a, b]) => { const [x, y] = POINTS[a], [u, v] = POINTS[b]; return <path key={`${a}-${b}`} className="cites" d={`M${x} ${y}Q${(x + u) / 2 + (v - y) * .16} ${(y + v) / 2 - (u - x) * .16} ${u} ${v}`} /> })}
        {[...marks].map(([i, k]) => { const [x, y] = POINTS[i]; return (
          <g key={i} className={k} transform={`translate(${x} ${y})`} onPointerEnter={() => setOver(i)} onPointerLeave={() => setOver(null)} onClick={onOpen && (() => onOpen(IDS[i]))}>
            {k !== 'place' && <circle className="halo" r={3.3} />}{k === 'gone' ? <><circle className="body" r={2} /><path d="M-.9-.9L.9.9M.9-.9L-.9.9" /></> : <circle className="body" r={k === 'place' ? .62 : 1.55} />}
          </g>) })}
      </svg>
      {over !== null && <p className="craft-tip" style={{ left: `${Math.min(POINTS[over][0], 62)}%`, top: `${POINTS[over][1] + 3}%` }}><b>§ {IDS[over]}</b> {TITLES[over]}</p>}
    </div></div>
  )
}
