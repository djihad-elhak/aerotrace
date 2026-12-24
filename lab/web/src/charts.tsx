import { useMemo, useState } from 'react'
import type { Metrics, Outcome, OutcomeRow, Rate } from './api'
import { OUTCOMES, percent, systemName } from './ui'

function Interval({ rate, name }: { rate: Rate | null; name: string }) {
  if (!rate) return <span className="muted">Not tested</span>
  const x = (v: number) => `${v * 100}%`
  return (
    <span className="interval" role="img" aria-label={`${name}: ${percent(rate.value)}, 95% interval ${percent(rate.low)} to ${percent(rate.high)}, ${rate.k} of ${rate.n}`}>
      <span className="track">
        <span className="whisker" style={{ left: x(rate.low), width: x(rate.high - rate.low) }} />
        <span className="dot" style={{ left: x(rate.value) }} />
      </span>
      <span className="num">{percent(rate.value)}</span>
    </span>
  )
}

/** Each system on a common 0 to 100% scale: estimate and 95% interval, never a bare number. */
export function Evidence({ runs, note = true }: { runs: { id: string; system: string; metrics: Metrics | null; label?: string }[]; note?: boolean }) {
  return (
    <figure className="evidence">
      <div className="ev-row ev-head" aria-hidden="true"><span /><span>Correct answers</span><span>Answers it should have refused</span></div>
      {runs.map((r) => (
        <div className="ev-row" key={r.id}>
          <span className="ev-name">{r.label ?? systemName(r.system)}</span>
          {r.metrics ? (
            <>
              <span className="ev-cell"><span className="ev-small" aria-hidden="true">Correct</span><Interval rate={r.metrics.correct} name="Correct answers" /></span>
              <span className="ev-cell bad"><span className="ev-small" aria-hidden="true">Should have refused</span><Interval rate={r.metrics.false_answers} name="Answers it should have refused" /></span>
            </>
          ) : <span className="muted ev-wait">Waiting for results</span>}
        </div>
      ))}
      {note && <figcaption>Dot: share of questions. Line: 95% confidence interval. When two lines overlap widely, the test cannot tell the systems apart; open the comparison to check.</figcaption>}
    </figure>
  )
}

function Stroke({ o, x, w }: { o: Outcome; x: number; w: number }) {
  if (o === 'correct' || o === 'refused') return <rect x={x} y={0} width={w} height={34} className={o === 'correct' ? 'good' : 'refused'} />
  if (o === 'missed') return <rect x={x + .1} y={24} width={w - .2} height={9.4} className="none" />
  return <rect x={x} y={24} width={w} height={10} className="bad" />
}
const KEY: [Outcome, string][] = [['correct', 'Correct'], ['wrong', 'Wrong, or answered when it should have refused'], ['missed', 'No answer'], ['refused', 'Rightly refused']]

/** One column per question, easiest first: a gap in one row only is where the systems really differ. */
export function OutcomeMap({ runs, rows }: { runs: { id: string; system: string }[]; rows: OutcomeRow[] }) {
  const [at, setAt] = useState<number | null>(null)
  const { ordered, split } = useMemo(() => {
    const good = (r: OutcomeRow) => runs.filter((x) => OUTCOMES[r.outcomes[x.id]].good).length
    const sort = (yes: boolean) => rows.filter((r) => r.answerable === yes).sort((a, b) => good(b) - good(a))
    const a = sort(true); return { ordered: [...a, ...sort(false)], split: a.length }
  }, [runs, rows])
  const gap = split && split < ordered.length ? 2 : 0, width = ordered.length + gap, x = (i: number) => i + (i >= split ? gap : 0)
  const locate = (e: React.PointerEvent<SVGSVGElement>) => { const b = e.currentTarget.getBoundingClientRect(), u = ((e.clientX - b.left) / b.width) * width; const i = ordered.findIndex((_, n) => u >= x(n) && u < x(n) + 1); setAt(i < 0 ? null : i) }
  const q = at === null ? null : ordered[at]
  return (
    <div className="map">
      <div className="map-row" aria-hidden="true"><span /><span className="map-axis"><span>{split} answerable questions, easiest first</span>{gap > 0 && <span>{ordered.length - split} to refuse</span>}</span></div>
      {runs.map((r) => { const t = (o: Outcome) => ordered.filter((y) => y.outcomes[r.id] === o).length; return (
        <div className="map-row" key={r.id}><span className="ev-name">{systemName(r.system)}</span>
          <svg viewBox={`0 0 ${width} 34`} preserveAspectRatio="none" role="img" aria-label={`${systemName(r.system)}: ${t('correct')} correct, ${t('wrong')} wrong, ${t('missed')} without answer, ${t('refused')} rightly refused, ${t('false_answer')} answered by mistake`} onPointerMove={locate} onPointerLeave={() => setAt(null)}>
            <rect width={width} height={34} fill="transparent" />{at !== null && <rect x={x(at) - .15} y={-5} width={1.3} height={44} className="hover" />}
            {ordered.map((y, i) => <Stroke key={y.key} o={y.outcomes[r.id]} x={x(i) + .12} w={.76} />)}
          </svg></div>
      ) })}
      <p className="map-read">{q ? <><b>{q.question}</b> {runs.map((r) => `${systemName(r.system)}: ${OUTCOMES[q.outcomes[r.id]].label.toLowerCase()}`).join('; ')}</> : 'Point at a column to read the question.'}</p>
      <p className="map-key">{KEY.map(([o, t]) => <span key={o}><svg viewBox="0 0 1 34" preserveAspectRatio="none" aria-hidden="true"><Stroke o={o} x={0} w={1} /></svg>{t}</span>)}</p>
    </div>
  )
}
