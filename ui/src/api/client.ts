/** Owns API endpoints and converts transport payloads into validated UI data. */
import type { Config, McpInfo, Review, RunData, SavedRun, ScheduleStep, Step, TraceRecord } from '../domain/types.ts'

import { request } from './http.ts'
import type { Result } from './http.ts'
import { object, finite, rows, review, summary, revision, count, validStep, recoveryStepKey } from './validate.ts'
import type { ScheduleFile, Upload } from '../domain/project.ts'
export type { Result } from './http.ts'

/** Keep malformed blocks local so the rest of a saved run can still be reviewed. */
/** A run still in progress has no results yet; the screen says so and checks again. */
export const RUNNING = 'This run is still running. It opens here when it finishes.'
export async function getRun(id: string): Promise<Result<RunData>> {
  if (!id) return { data: null, error: 'Choose a saved run.' }
  const result = await request<unknown>(`/api/runs/${encodeURIComponent(id)}`)
  if (result.status === 409) return { data: null, error: RUNNING }
  if (result.error) return { data: null, error: result.error }
  const data = result.data
  if (!object(data) || !object(data.summary) || !summary(data.summary) || !object(data.steps) || !rows(data.reviews, review)) return { data: null, error: 'This run has an unreadable structure. Please retry.' }
  const steps = Object.fromEntries(Object.entries(data.steps).map(([key, value]) => [key, keptStep(key, value)])) as Record<string, Step>
  const revisions = rows(data.revisions, revision) ? data.revisions as RunData['revisions'] : undefined
  return { data: { id, summary: data.summary, steps, reviews: data.reviews as Review[], revisions }, error: null }
}
export async function getRuns(): Promise<Result<SavedRun[]>> {
  const result = await request<unknown>('/api/runs')
  return result.error ? { data: null, error: result.error } : Array.isArray(result.data) && result.data.every(row => object(row) && summary(row) && typeof row.id === 'string' && (row.updated == null || (typeof row.updated === 'string' && Number.isFinite(Date.parse(row.updated))))) ? { data: result.data as SavedRun[], error: null } : { data: null, error: 'The run list could not be read. Please retry.' }
}
export async function getConfig(): Promise<Result<Config>> {
  const result = await request<unknown>('/api/config')
  return result.error ? { data: null, error: result.error } : object(result.data) && (result.data.model == null || typeof result.data.model === 'string') && typeof result.data.key_set === 'boolean' && typeof result.data.offline === 'boolean' ? { data: result.data as unknown as Config, error: null } : { data: null, error: 'The model configuration could not be read.' }
}
export async function saveReview(run: string, record: Omit<Review, 'time'>): Promise<Result<Review>> {
  const result = await request<unknown>(`/api/runs/${encodeURIComponent(run)}/reviews`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(record) })
  return result.error ? { data: null, error: result.error } : review(result.data) ? { data: result.data as Review, error: null } : { data: null, error: 'The saved review could not be confirmed. Reload before retrying.' }
}
export async function getPage(doc: string, page: number, quote: string): Promise<Result<{ url: string; highlight: boolean; ocr: boolean }>> {
  return request(`/api/page?${new URLSearchParams({ doc, page: String(page), quote })}`, undefined, {
    message: 'Could not load this page. Please retry.',
    httpError: status => `Could not load this page (HTTP ${status}). Please retry.`,
    decode: async response => {
      if (!response.headers.get('Content-Type')?.startsWith('image/')) return { data: null, error: 'This response is not a page image. Please retry.' }
      return { data: { url: URL.createObjectURL(await response.blob()), highlight: response.headers.get('X-Highlight') === 'found', ocr: response.headers.get('X-Text-Source') === 'ocr' }, error: null }
    },
  })
}

interface RunStatus { state: 'running' | 'done' | 'failed' | 'unknown'; error: string | null }
export async function startDemo(name: string): Promise<Result<{ id: string; state: 'running' }>> {
  const result = await request<unknown>('/api/runs', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name, manifest: 'examples/demo/project.json' }) })
  if (result.status === 409) return { data: null, error: 'A run with this name already exists. Wait until the next minute before running the demo again.' }
  return result.error ? { data: null, error: result.error } : object(result.data) && result.data.id === name && result.data.state === 'running' ? { data: { id: name, state: 'running' }, error: null } : { data: null, error: 'Could not confirm the new run. Refresh Runs before trying again.' }
}
export async function getRunStatus(name: string): Promise<Result<RunStatus>> {
  const result = await request<unknown>(`/api/runs/${encodeURIComponent(name)}/status`)
  return result.error ? { data: null, error: result.error } : object(result.data) && ['running', 'done', 'failed', 'unknown'].includes(String(result.data.state)) && (result.data.error == null || typeof result.data.error === 'string') ? { data: result.data as unknown as RunStatus, error: null } : { data: null, error: 'The run status could not be read. Please retry.' }
}
/** Poll without overlapping calls; cleanup also discards an in-flight response. */
export function pollRun(name: string, onChanged: (status: RunStatus) => void, onError: (text: string) => void): () => void {
  let active = true
  let consecutiveErrors = 0
  let timer: ReturnType<typeof setTimeout>
  const poll = async () => {
    const result = await getRunStatus(name)
    if (!active) return
    if (result.error) {
      consecutiveErrors++
      onError(result.error)
    } else {
      consecutiveErrors = 0
      if (result.data) onChanged(result.data)
    }
    // Four consecutive errors end monitoring; a new job can start a fresh monitor.
    if (consecutiveErrors < 4 && (result.error || result.data?.state === 'running')) {
      timer = setTimeout(poll, 3000 * 2 ** Math.max(0, consecutiveErrors - 1))
    }
  }
  timer = setTimeout(poll, 3000)
  return () => { active = false; clearTimeout(timer) }
}

/** Moves an upload no run uses to the server's trash; a file a run uses is kept (409). */
export async function removeUpload(project: string, file: string): Promise<Result<{ removed: string }>> {
  return request<{ removed: string }>(`/api/uploads/${encodeURIComponent(project)}/${encodeURIComponent(file)}`, { method: 'DELETE' })
}
function scheduleStep(value: unknown): value is ScheduleStep {
  return object(value) && rows(value.rows, row => object(row) && count(row.row) && typeof row.activity === 'string' && typeof row.need_by === 'string' && typeof row.item === 'string')
}
/** Keep a readable schedule.json, and A3a substitute checks. Those checks are evidence, not review tools. */
function keptStep(key: string, value: unknown): Step {
  if (key === 'schedule' && scheduleStep(value)) return value
  if (recoveryStepKey(key)) {
    if (validStep(key, value) && !(object(value) && value.error)) return value as Step
    // An unreadable substitute check is omitted. It is never "This step could not be read."
    // A saved error stays on the stub so the recovery card can show it. It is not a review error.
    const error = object(value) && typeof value.error === 'string' && value.error.trim() ? value.error : ''
    return { findings: [], needs_human: [], doc: '', run: { tool: key }, ...(error ? { error } : {}) } as unknown as Step
  }
  if (validStep(key, value) && !(object(value) && value.error)) return value as Step
  const error = object(value) && typeof value.error === 'string' && value.error.trim() ? value.error : 'This step could not be read. Please retry.'
  return { error, findings: [], results: [], rerun: [], untouched: [], needs_human: [], doc: '', run: { tool: key } } as unknown as Step
}
function sentence(text: string): string {
  const trimmed = text.trim()
  return `${trimmed.charAt(0).toUpperCase()}${trimmed.slice(1)}.`.replace(/\.\.$/, '.')
}
/** One message per bad row (`errors`), else the single `error` string. Shown as text, never as HTML. */
function rowErrors(body: unknown): string[] {
  if (!object(body)) return []
  const listed = Array.isArray(body.errors) ? body.errors : Array.isArray(body.error) ? body.error : null
  if (listed) {
    const lines = listed.filter((line): line is string => typeof line === 'string' && !!line.trim())
    if (lines.length) return lines
  }
  return typeof body.error === 'string' ? body.error.split(/\r?\n/).map(line => line.trim()).filter(Boolean) : []
}

export async function uploadPdf(project: string, file: File): Promise<Result<Upload>> {
  const result = await request<unknown>(`/api/uploads/${encodeURIComponent(project)}/${encodeURIComponent(file.name)}`,
    { method: 'PUT', headers: { 'Content-Type': 'application/pdf' }, body: file })
  if (result.error) return { data: null, error: result.error }
  const data = result.data
  return object(data) && typeof data.file === 'string' && typeof data.name === 'string' && count(data.pages) && Array.isArray(data.empty_pages)
    ? { data: data as unknown as Upload, error: null } : { data: null, error: 'The upload could not be confirmed. Please retry.' }
}
/** At most 20 row messages, then how many remain. Each line names the file that failed. */
function csvErrors(name: string, lines: string[], status: number): string {
  if (!lines.length) return `${name}: Could not load this information (HTTP ${status}). Please retry.`
  const shown = lines.slice(0, 20).map(line => `${name}: ${sentence(line)}`)
  const more = lines.length - shown.length
  if (more > 0) shown.push(`and ${more} more rows`)
  return shown.join('\n')
}
/** Schedule CSV. The server accepts this only as text/csv (a PDF content type is rejected). */
export async function uploadCsv(project: string, file: File): Promise<Result<ScheduleFile>> {
  if (!file.name.toLowerCase().endsWith('.csv')) return { data: null, error: 'Choose a .csv file.' }
  try {
    const response = await fetch(`/api/uploads/${encodeURIComponent(project)}/${encodeURIComponent(file.name)}`,
      { method: 'PUT', headers: { 'Content-Type': 'text/csv' }, body: file })
    const body: unknown = await response.json().catch(() => null)
    if (!response.ok) return { data: null, error: csvErrors(file.name, rowErrors(body), response.status) }
    return object(body) && typeof body.file === 'string' && body.file && typeof body.name === 'string' && body.name && count(body.rows)
      ? { data: { file: body.file, name: body.name, rows: body.rows as number }, error: null }
      : { data: null, error: `${file.name}: The upload could not be confirmed. Please retry.` }
  } catch {
    return { data: null, error: `${file.name}: Could not load this information. Please retry.` }
  }
}
export async function startProject(project: string, name: string, manifest: Record<string, unknown>): Promise<Result<{ id: string }>> {
  const result = await request<unknown>(`/api/uploads/${encodeURIComponent(project)}/run`,
    { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name, manifest }) })
  if (result.error) return { data: null, error: result.error }
  return object(result.data) && result.data.id === name ? { data: { id: name }, error: null } : { data: null, error: 'Could not confirm the new run. Open Runs before trying again.' }
}

const traceRecord = (value: unknown) => object(value) && (value.kind === 'tool' || value.kind === 'model')
  && typeof value.time === 'string' && finite(value.seconds) && finite(value.cost_usd) && (value.error == null || typeof value.error === 'string')
export async function getTrace(id: string): Promise<Result<{ records: TraceRecord[]; available: boolean }>> {
  return traceResult(await request<unknown>(`/api/runs/${encodeURIComponent(id)}/trace`))
}
/** The latest tool calls on this machine, including those made over MCP outside any project run. */
export async function getRecentTrace(): Promise<Result<{ records: TraceRecord[]; available: boolean }>> {
  return traceResult(await request<unknown>('/api/trace/recent?limit=50'))
}
function traceResult(result: Result<unknown>): Result<{ records: TraceRecord[]; available: boolean }> {
  if (result.error) return { data: null, error: result.error }
  const data = result.data
  return object(data) && typeof data.available === 'boolean' && Array.isArray(data.records)
    ? { data: { available: data.available, records: data.records.filter(traceRecord) as TraceRecord[] }, error: null }
    : { data: null, error: 'The trace could not be read. Please retry.' }
}
export async function getMcp(): Promise<Result<McpInfo>> {
  const result = await request<unknown>('/api/mcp')
  if (result.error) return { data: null, error: result.error }
  const data = result.data
  return object(data) && object(data.stdio) && object(data.http) && typeof data.http.url === 'string' && typeof data.http.command === 'string'
    && rows(data.tools, tool => object(tool) && typeof tool.name === 'string' && typeof tool.summary === 'string' && Array.isArray(tool.inputs))
    ? { data: data as unknown as McpInfo, error: null } : { data: null, error: 'The MCP details could not be read. Please retry.' }
}
