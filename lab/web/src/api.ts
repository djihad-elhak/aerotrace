export type Role = 'viewer' | 'researcher' | 'owner'
export type Workspace = { id: string; name: string; role: Role }
export type Me = { user: { id: string; name: string; email: string; two_factor: boolean }; csrf_token: string; demo: boolean; workspaces: Workspace[] }
export type Rate = { k: number; n: number; value: number; low: number; high: number }
export type Metrics = {
  correct: Rate | null; wrong: Rate | null; missed: Rate | null; false_answers: Rate | null; latency_ms: number | null
}
export type Run = { id: string; system: string; status: 'awaiting' | 'complete'; metrics: Metrics | null; reported_model: string | null; completed_at: string | null }
export type Ref = { id: string; name: string }
export type Experiment = {
  id: string; name: string; model: string; split: string; created_at: string; created_by: string; question_set: Ref; runs: Run[]
}
export type ExperimentDetail = Experiment & {
  hypothesis: string; conclusion: string; questions: number; config: Record<string, string | number | boolean>
}
export type LabelledRun = Run & { experiment: Ref; model: string; split: string; question_set: Ref }
export type Outcome = 'correct' | 'wrong' | 'missed' | 'refused' | 'false_answer'
export type Verdict = 'correct' | 'partial' | 'incorrect' | 'unsure'
export type Claim = { text: string; citation: string | null; kept: boolean; reason: string }
export type Item = {
  id: string; key: string; question: string; citation: string | null; facts: string[]; outcome: Outcome; answer: string
  claims: Claim[]; latency_ms: number | null; reviews: { by: string; mine: boolean; verdict: Verdict; note: string }[]
}
export type RunDetail = LabelledRun & { agreement: { judged: number; same: number; kappa: number | null }; items: Item[] }
export type Paired = { difference: number; low: number; high: number; gained: number; lost: number; p_value: number }
export type Comparison = {
  runs: LabelledRun[]
  differences: (null | { correct: Paired | null; refused: Paired | null })[]
  rows: { key: string; question: string; citation: string | null; cells: { outcome: Outcome; answer: string }[] }[]
}
export type Question = { id: string; key: string; text: string; citation: string | null; facts: string[]; split: string }
export type QuestionSet = {
  id: string; name: string; description: string; created_at: string; locked: boolean
  splits: Record<string, { answerable: number; unanswerable: number }>
}
export type Section = {
  id: string; title: string; part: number; part_name: string; subpart: string; paragraphs: { path: string[]; text: string }[]
  links: string[]; cited_by: string[]; amendments: { number: string; register: string; date: string }[]
}
export type SearchHit = { section: string; citation: string; title: string; part: number; excerpt: string }
export type Impact = {
  changed: string; title: string; direct: { citation: string; title: string }[]
  transitive: { citation: string; title: string; via: string }[]; suggested: { citation: string; title: string; similarity: number }[]
}
export type Event = { id: number; at: string; actor: string; action: string; target: string; address?: string }

export type OutcomeRow = { key: string; question: string; answerable: boolean; outcomes: Record<string, Outcome> }

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

let csrf = '', isDemo = false, reopening: Promise<Me | null> | null = null
export const setSession = (m: Me) => { csrf = m.csrf_token; isDemo = m.demo }
export const csrfToken = () => csrf
let onSignedOut = () => {}
export const whenSignedOut = (f: () => void) => { onSignedOut = f }

let onReopened: (m: Me) => void = () => {}
export const whenReopened = (f: (m: Me) => void) => { onReopened = f }

/** The public demo sleeps when nobody uses it and wakes with an empty list of visitors. Come back in silently, once for all waiting requests. */
export function reopenDemo(): Promise<Me | null> {
  if (!isDemo) return Promise.resolve(null)
  return reopening ??= fetch('/api/auth/demo', { method: 'POST', credentials: 'same-origin' })
    .then(async (r) => { if (!r.ok) return null; const m = await r.json() as Me; setSession(m); onReopened(m); return m })
    .catch(() => null).finally(() => { reopening = null })
}

export async function api<T>(path: string, method = 'GET', body?: unknown, extra: Record<string, string> = {}, again = true): Promise<T> {
  const raw = body instanceof Blob
  let r: Response
  try {
    r = await fetch('/api' + path, {
      method, credentials: 'same-origin',
      headers: { ...(method === 'GET' ? {} : { 'X-CSRF-Token': csrf }), ...(body === undefined ? {} : { 'Content-Type': 'application/json' }), ...extra },
      body: body === undefined ? undefined : raw ? body : JSON.stringify(body),
    })
  } catch { throw new ApiError('The server cannot be reached. Check your connection and try again.', 0) }
  if (r.status === 204) return undefined as T
  const data = await r.json().catch(() => null)
  if (!r.ok) {
    if (r.status === 401 && !path.startsWith('/auth/')) {
      if (again && await reopenDemo()) return api<T>(path, method, body, extra, false)
      onSignedOut()
    }
    throw new ApiError(typeof data?.detail === 'string' ? data.detail : 'The request failed. Try again.', r.status)
  }
  return data as T
}
