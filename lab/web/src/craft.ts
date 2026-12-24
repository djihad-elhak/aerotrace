/** Where each section of the rules sits on the aircraft, chosen by its subject.
    Paragraph numbers mean the same thing in parts 23, 25, 27 and 29, so the number decides.
    Coordinates are percentages of img/plan.webp, a square picture with the nose up. */
import data from './map.json'

export type Zone = 'deck' | 'wings' | 'structure' | 'cabin' | 'engines' | 'trail'
export const ZONES: [Zone, string, string][] = [
  ['deck', 'Flight deck', 'Equipment and operation'], ['wings', 'Wings', 'Flight and handling'], ['structure', 'Airframe', 'Loads and structure'],
  ['cabin', 'Cabin and tail', 'Design and construction'], ['engines', 'Engines', 'Power, propellers and noise'], ['trail', 'Behind the aircraft', 'Certification, repair and records'],
]
export function zoneOf(id: string): Zone {
  const [part, n] = id.split('.').map((x) => parseInt(x))
  if ([1, 21, 26, 39, 43, 45].includes(part)) return 'trail'
  if ([33, 34, 35, 36].includes(part)) return 'engines'
  if (part === 23) return n < 2100 ? 'trail' : n < 2200 ? 'wings' : n < 2300 ? 'structure' : n < 2400 ? 'cabin' : n < 2500 ? 'engines' : 'deck'
  return n < 20 ? 'trail' : n < 300 ? 'wings' : n < 600 ? 'structure' : n < 900 ? 'cabin' : n < 1300 ? 'engines' : 'deck'
}

type P = [number, number]
const halton = (i: number, b: number) => { let f = 1, r = 0; for (i++; i > 0; i = Math.floor(i / b)) { f /= b; r += f * (i % b) } return r }
const mix = (a: P, b: P, t: number): P => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]
/** A point inside the four corners a, b (front edge) and c, d (rear edge). */
const inside = (a: P, b: P, c: P, d: P, u: number, v: number) => mix(mix(a, b, u), mix(c, d, u), v)
const side = (p: P, i: number): P => (i % 2 ? p : [100 - p[0], p[1]])

// Two sides take turns, so each side needs its own sequence (i >> 1): base 2 follows even and odd numbers.
const place: Record<Zone, (i: number, n: number) => P> = {
  deck: (i) => { const y = 6 + 17 * halton(i, 2); return [50 + (halton(i, 3) - .5) * 7.4 * Math.min(1, Math.sqrt((y - 4) / 9)), y] },
  wings: (i) => { const j = i >> 1, u = halton(j, 2) * .93 + .03, v = .12 + halton(j, 3) * .7; return side(u < .32 ? inside([55.4, 35.5], [65.5, 42.2], [55.4, 48.5], [65, 48.5], u / .32, v) : inside([65.5, 42.2], [92.6, 60.1], [65, 48.5], [93.2, 61.4], (u - .32) / .68, v), i) },
  structure: (i) => { const j = i >> 1; return side([50 + 2.7 + halton(j, 3) * 1.1, 26 + 46 * halton(j, 2)], i) },
  cabin: (i) => { const j = i >> 1, u = halton(j, 5); return i % 4 < 2 ? side(inside([53.4, 80.8], [63.4, 88.9], [52.6, 85.8], [63.4, 90], u, .1 + .8 * halton(j, 3)), i) : [50 + (halton(j, 3) - .5) * 4.4, 25 + 49 * u] },
  engines: (i) => { const j = i >> 1; return side([64.1 + (halton(j, 3) - .5) * 4.6, 32 + 6.6 * halton(j, 2)], i) },
  trail: (i, n) => side([64.1 + (halton(i >> 1, 3) - .5) * 3, 58 + 38 * ((i + .5) / n)], i),
}

export const IDS = data.sections.map(([id]) => id), TITLES = data.sections.map(([, t]) => t), LINKS = data.links as [number, number][]
export const AT = new Map(IDS.map((id, i) => [id, i]))
export const ZONE = IDS.map(zoneOf)
export const POINTS = (() => {
  const count = {} as Record<Zone, number>, total = {} as Record<Zone, number>
  for (const z of ZONE) total[z] = (total[z] ?? 0) + 1
  return ZONE.map((z) => { count[z] = (count[z] ?? -1) + 1; return place[z](count[z], total[z]) })
})()
export const sectionOf = (citation: string) => citation.match(/\d+\.\d+[a-z]?/)?.[0] ?? ''
