import { ApiError, csrfToken, reopenDemo } from './api'

export type Passage = { citation: string; title: string; part: number; score: number; text: string; words: number | null; meaning: number | null; fused: number | null; document: Place | null }
export type Place = { id: string; page: number; passage: string }
/** Several passages can share a citation, for example two requirements on one page. */
export const keyOf = (x: { citation: string | null; document?: Place | null }) => x.document?.passage ?? x.citation ?? ''
export type Searched = { parts: number[]; searched: number; of: number; expanded: string; read: number; passages: Passage[]; best: number; needed: number; relevant: boolean; private?: number }
export type Claim = { text: string; citation: string | null; reason: string; document?: Place | null }
export type Answer = {
  question: string; status: 'answered' | 'extract' | 'refused'; text: string; claims: Claim[]; rejected: Claim[]
  sources: { citation: string; text: string; document?: Place | null }[]; timings: Record<string, number>; model: string | null; model_unavailable: boolean
}
export type Others = { closed_book: string | null; naive_rag: string | null }

export type Tool = 'search' | 'read' | 'impact' | 'compare'
export type Step = { n: number; tool: Tool; args: Record<string, string>; why: string; ok?: boolean; found?: string[]; seconds?: number; said?: string }
export type Affected = { citation: string; title: string; via?: string }
export type AgentReport = {
  id?: string; task: string; claims: Claim[]; removed: Claim[]; note: string; model: string; seconds: number; markdown: string
  impacts: { changed: string; title: string; direct: Affected[]; transitive: Affected[]; suggested: Affected[]; test_sheets: { id: string; title: string; impact: string }[] }[]
  comparisons: { a: string; b: string; title_a: string; title_b: string; only_a: string[]; only_b: string[]; same: boolean; text_a: string; text_b: string }[]
  sources: { citation: string; title: string; text: string }[]; steps: Omit<Step, 'n'>[]
  approved_by?: string | null; approved_at?: string | null
}
export type About = { available: boolean; model: string | null; sent_to: string[]; calls_left: number; agent_calls: number; private_to_model?: boolean; offline?: boolean }

/** One JSON object per line. Each is handed over the moment it arrives. */
export async function stream(path: string, body: unknown, on: (event: string, data: never) => void, signal: AbortSignal): Promise<void> {
  const lost = 'The connection was lost before the answer was complete. Try again.'
  const send = () => fetch('/api' + path, { method: 'POST', credentials: 'same-origin', signal, headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrfToken() }, body: JSON.stringify(body) })
  let r: Response
  try {
    r = await send()
    if (r.status === 401 && await reopenDemo()) r = await send()
  } catch (e) { if (signal.aborted) return; throw new ApiError('The server cannot be reached. Check your connection and try again.', 0) }
  if (!r.ok || !r.body) {
    const d = await r.json().catch(() => null)
    throw new ApiError(typeof d?.detail === 'string' ? d.detail : 'The request failed. Try again.', r.status)
  }
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader()
  let rest = '', last = ''
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      const lines = (rest + value).split('\n')
      rest = lines.pop()!
      for (const l of lines) {
        const { event, data } = JSON.parse(l)
        if (event === 'error') throw new ApiError(data, 503)
        on(last = event, data as never)
      }
    }
  } catch (e) { if (signal.aborted) return; throw e instanceof ApiError ? e : new ApiError(lost, 0) }
  if (!signal.aborted && !['answer', 'others', 'report'].includes(last)) throw new ApiError(lost, 0)
}

/** A question typed on the public page, on its way to the Ask page. It never goes into an address. */
let waiting = ''
export const handOver = (q: string) => { waiting = q; dispatchEvent(new Event('aerotrace:ask')) }
export const takeOver = () => { const q = waiting; waiting = ''; return q }

export function download(name: string, text: string) {
  const a = document.createElement('a'), url = URL.createObjectURL(new Blob([text], { type: 'text/markdown' }))
  a.href = url; a.download = name; a.click()
  setTimeout(() => URL.revokeObjectURL(url), 5000)
}
