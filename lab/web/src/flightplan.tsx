export type Leg = { label: string; state: 'done' | 'now' | 'next' | 'off'; detail?: string }
/** The work as a route: passed waypoints, the active leg, and what is still ahead. */
export const FlightPlan = ({ legs }: { legs: Leg[] }) => (
  <ol className="plan">{legs.map((l) => <li key={l.label} className={l.state} aria-current={l.state === 'now' ? 'step' : undefined}><b>{l.label}</b><span>{l.detail ?? (l.state === 'now' ? 'Now' : '')}</span></li>)}</ol>
)
