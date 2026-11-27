import type { Config, McpInfo, Review, RunData, SavedRun, Step, TraceRecord } from './types.ts'

export type Result<T> = { data: T; error: null } | { data: null; error: string }
export const message = 'Could not load this information. Please retry.'
/** Fetch errors are data, including malformed JSON and unavailable local service. */
export async function request<T>(url: string, init?: RequestInit): Promise<Result<T>> {
  try {
    const response = await fetch(url, init)
    if (!response.ok) return { data: null, error: `Could not load this information (HTTP ${response.status}). Please retry.` }
    return { data: await response.json() as T, error: null }
  } catch { return { data: null, error: message } }
}
const object = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value)
const finite = (value: unknown) => typeof value === 'number' && Number.isFinite(value)
const strings = (value: unknown) => Array.isArray(value) && value.every(item => typeof item === 'string')
const rows = (value: unknown, valid: (row: unknown) => boolean) => Array.isArray(value) && value.every(valid)
const cite = (value: unknown) => object(value) && typeof value.doc === 'string' && finite(value.page) && Number.isInteger(value.page) && Number(value.page) >= 1 && typeof value.quote === 'string' && typeof value.verified === 'boolean'
const finding = (value: unknown) => object(value) && typeof value.requirement_id === 'string' && typeof value.doc === 'string' && ['complies', 'deviates', 'missing', 'needs_human'].includes(String(value.verdict)) && finite(value.confidence) && typeof value.reason === 'string' && typeof value.decided_by === 'string' && strings(value.needs) && (value.evidence == null || cite(value.evidence))
const input = (value: unknown) => object(value) && typeof value.package === 'string' && typeof value.name === 'string' && finite(value.value) && typeof value.unit === 'string' && cite(value.cite)
const interfaceResult = (value: unknown) => object(value) && ['fault_duty', 'voltage_match', 'secondary_protection', 'ups_bypass', 'chiller_feeder', 'generator_ats', 'ground_fault'].includes(String(value.rule)) && typeof value.from_package === 'string' && typeof value.to_package === 'string' && ['PASS', 'INVESTIGATE', 'INDETERMINATE'].includes(String(value.state)) && rows(value.inputs, input) && typeof value.calc === 'string' && ['result', 'limit', 'margin_pct'].every(key => value[key] == null || finite(value[key])) && strings(value.assumptions) && strings(value.needs) && typeof value.action === 'string'
const review = (value: unknown) => object(value) && typeof value.key === 'string' && ['accept', 'override', 'resolve', 'reopen'].includes(String(value.decision)) && typeof value.time === 'string' && Number.isFinite(Date.parse(value.time)) && typeof value.note === 'string' && typeof value.reviewer === 'string'
const packageRecord = (value: unknown) => value == null || (object(value) && typeof value.package === 'string' && typeof value.type === 'string' && typeof value.doc === 'string')
const revision = (value: unknown) => object(value) && typeof value.old === 'string' && !!value.old.trim() && typeof value.new === 'string' && !!value.new.trim() && (value.package == null || typeof value.package === 'string')
const summary = (value: unknown) => object(value) && (value.cost_known === undefined || typeof value.cost_known === 'boolean') && ['cost_usd', 'original_cost_usd', 'cache_hits', 'seconds'].every(key => value[key] == null || finite(value[key])) && (value.project == null || typeof value.project === 'string') && (value.revisions == null || rows(value.revisions, revision)) && (value.steps == null || rows(value.steps, row => typeof row === 'string' || (object(row) && typeof row.step === 'string' && (row.error == null || typeof row.error === 'string') && (row.reason == null || typeof row.reason === 'string') && (row.skipped == null || typeof row.skipped === 'boolean' || typeof row.skipped === 'string'))))
const pageText = (value: unknown) => value == null || (object(value) && Number.isInteger(value.page) && Number(value.page) >= 1 && typeof value.text === 'string')
const changes = (value: unknown) => rows(value, row => object(row) && ['modified', 'added', 'removed'].includes(String(row.type)) && ['layout', 'value', 'wording'].includes(String(row.class)) && typeof row.requirement === 'boolean' && pageText(row.old) && pageText(row.new) && typeof row.removed_words === 'string' && typeof row.added_words === 'string' && (row.confidence == null || fraction(row.confidence)))
const count = (value: unknown) => finite(value) && Number.isInteger(value) && Number(value) >= 0
const fraction = (value: unknown) => finite(value) && Number(value) >= 0 && Number(value) <= 1
const cost = (value: unknown) => object(value) && finite(value.cost_usd) && finite(value.seconds) && count(value.calls)
const reverify = (value: unknown) => object(value) && count(value.total) && count(value.found) && Number(value.found) <= Number(value.total) && typeof value.summary === 'string' && rows(value.failures, row => object(row) && typeof row.file === 'string' && typeof row.location === 'string' && typeof row.reason === 'string' && (row.doc == null || typeof row.doc === 'string') && (row.page == null || Number.isInteger(row.page)))
function scorecard(value: Record<string, unknown>): boolean {
  if (!['set', 'gold', 'pred'].every(key => typeof value[key] === 'string') || !object(value.metrics)) return false
  if (!Object.entries(value.metrics).every(([key, metric]) => {
    if (!object(metric) || metric.id !== key || !['id', 'outcome', 'target', 'reason'].every(field => typeof metric[field] === 'string') || !['PASS', 'FAIL', 'not run'].includes(String(metric.status))) return false
    return metric.value === null || typeof metric.value === 'string' || finite(metric.value) || (object(metric.value) && Object.values(metric.value).every(key === 'B2' ? cost : finite))
  })) return false
  if (value.reliability !== undefined) {
    const table = value.reliability
    if (!object(table) || !count(table.count) || typeof table.uncalibrated !== 'boolean' || !rows(table.buckets, row => object(row) && typeof row.band === 'string' && count(row.count) && (row.accuracy === null || fraction(row.accuracy)) && (row.mean_confidence === null || fraction(row.mean_confidence)) && (row.within_target === null || typeof row.within_target === 'boolean'))) return false
  }
  return (value.synthetic === undefined || typeof value.synthetic === 'boolean') && strings(value.issues) && rows(value.dangerous_errors, row => object(row) && ['requirement', 'doc', 'gold', 'predicted'].every(key => typeof row[key] === 'string')) && rows(value.interfaces, row => object(row) && typeof row.id === 'string' && typeof row.correct === 'boolean' && (row.state === undefined || ['PASS', 'INVESTIGATE', 'INDETERMINATE'].includes(String(row.state))) && (row.result == null || finite(row.result)) && (row.reason === undefined || typeof row.reason === 'string')) && rows(value.adversarial, row => object(row) && typeof row.id === 'string' && typeof row.expect === 'string' && typeof row.correct === 'boolean') && object(value.costs) && Object.values(value.costs).every(cost) && reverify(value.reverification) && count(value.exit_code)
}
const dateString = (value: unknown) => typeof value === 'string' && Number.isFinite(Date.parse(value))
const dateResult = (row: unknown) => object(row) && typeof row.item === 'string' && dateString(row.order_by_earliest) && dateString(row.order_by_latest) && typeof row.calc === 'string' && finite(row.spare_days_min) && finite(row.spare_days_max) && ['on_track', 'at_risk', 'past_order_by'].includes(String(row.state))
  && (row.approve_by == null || dateString(row.approve_by)) && (row.submit_by == null || dateString(row.submit_by))
  && (row.cycles === undefined || count(row.cycles)) && (row.drivers === undefined || strings(row.drivers))
  && (row.action === undefined || typeof row.action === 'string') && (row.rank == null || (count(row.rank) && Number(row.rank) >= 1))
const leadTime = (value: unknown) => value == null || (object(value) && finite(value.weeks_min) && finite(value.weeks_max)
  && Number(value.weeks_min) >= 0 && Number(value.weeks_max) >= Number(value.weeks_min)
  && ['approval', 'order', 'unknown'].includes(String(value.basis)) && (value.cite == null || cite(value.cite)))
function validStep(key: string, value: unknown): boolean {
  if (key === 'bids') return rows(value, row => object(row) && typeof row.bidder === 'string' && typeof row.doc === 'string' && leadTime(row.lead_time) && rows(row.qualifications, cite) && (row.price == null || (object(row.price) && finite(row.price.value) && typeof row.price.unit === 'string' && cite(row.price.cite))))
  if (!object(value)) return false
  if (key === 'reverify') return reverify(value)
  if (key === 'scorecard') return scorecard(value)
  if (typeof value.error === 'string' && value.error.trim()) return true
  if (!object(value.run) || typeof value.run.tool !== 'string' || (value.run.cost_known !== undefined && typeof value.run.cost_known !== 'boolean')) return false
  if (key === 'extract') return rows(value.requirements, row => cite(row) && object(row) && typeof row.id === 'string' && typeof row.parameter === 'string' && (row.confidence == null || fraction(row.confidence))) && object(value.coverage) && finite(value.coverage.units) && finite(value.coverage.accounted) && strings(value.needs_human) && typeof value.doc === 'string'
  if (key.startsWith('package_') || key.startsWith('submittal_')) return typeof value.doc === 'string' && rows(value.findings, finding) && strings(value.needs_human) && packageRecord(value.package)
  if (key.startsWith('changes')) return (value.study_update_request == null || typeof value.study_update_request === 'string') && typeof value.same_document === 'boolean' && typeof value.addendum_like === 'boolean' && changes(value.changes) && rows(value.repointed, row => object(row) && typeof row.id === 'string' && Number.isInteger(row.old_page) && (row.new_page === null || Number.isInteger(row.new_page)) && ['unchanged', 'moved', 'stale', 'removed'].includes(String(row.status))) && rows(value.rerun, interfaceResult) && strings(value.untouched) && strings(value.needs_human)
  if (key === 'interfaces' || key === 'interfaces_current') return rows(value.results, interfaceResult) && (value.study_update_request == null || typeof value.study_update_request === 'string')
  if (key === 'dates') return rows(value.results, dateResult)
  if (key === 'level') return (value.delivery === undefined || rows(value.delivery, dateResult)) && rows(value.rows, row => object(row) && typeof row.requirement_id === 'string' && typeof row.shared_gap === 'boolean' && rows(row.cells, cell => object(cell) && typeof cell.bidder === 'string' && finding(cell.finding))) && (value.award == null || (object(value.award) && ['recommend', 'needs_human'].includes(String(value.award.state)) && finite(value.award.confidence) && (value.award.bidder == null || typeof value.award.bidder === 'string') && strings(value.award.reasons) && strings(value.award.open_items)))
  return false
}
/** Keep malformed blocks local so the rest of a saved run can still be reviewed. */
/** A run still in progress has no results yet; the screen says so and checks again. */
export const RUNNING = 'This run is still running. It opens here when it finishes.'
export async function getRun(id: string): Promise<Result<RunData>> {
  if (!id) return { data: null, error: 'Choose a saved run.' }
  const result = await request<unknown>(`/api/runs/${encodeURIComponent(id)}`)
  if (result.error?.includes('HTTP 409')) return { data: null, error: RUNNING }
  if (result.error) return { data: null, error: result.error }
  const data = result.data
  if (!object(data) || !object(data.summary) || !summary(data.summary) || !object(data.steps) || !rows(data.reviews, review)) return { data: null, error: 'This run has an unreadable structure. Please retry.' }
  const steps = Object.fromEntries(Object.entries(data.steps).map(([key, value]) => [key, validStep(key, value) && !(object(value) && value.error) ? value : { error: object(value) && typeof value.error === 'string' && value.error.trim() ? value.error : 'This step could not be read. Please retry.', findings: [], results: [], rerun: [], untouched: [], needs_human: [], doc: '', run: { tool: key } }])) as Record<string, Step>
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
export async function getPage(doc: string, page: number, quote: string): Promise<Result<{ url: string; highlight: boolean }>> {
  try {
    const response = await fetch(`/api/page?${new URLSearchParams({ doc, page: String(page), quote })}`)
    if (!response.ok) return { data: null, error: `Could not load this page (HTTP ${response.status}). Please retry.` }
    if (!response.headers.get('Content-Type')?.startsWith('image/')) return { data: null, error: 'This response is not a page image. Please retry.' }
    return { data: { url: URL.createObjectURL(await response.blob()), highlight: response.headers.get('X-Highlight') === 'found' }, error: null }
  } catch { return { data: null, error: 'Could not load this page. Please retry.' } }
}

export interface RunStatus { state: 'running' | 'done' | 'failed'; error: string | null }
export async function startDemo(name: string): Promise<Result<{ id: string; state: 'running' }>> {
  const runs = await getRuns()
  if (!runs.data) return { data: null, error: runs.error }
  if (runs.data.some(run => run.id === name)) return { data: null, error: 'A run with this name already exists. Wait until the next minute before running the demo again.' }
  const result = await request<unknown>('/api/runs', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name, manifest: 'examples/demo/project.json' }) })
  return result.error ? { data: null, error: result.error } : object(result.data) && result.data.id === name && result.data.state === 'running' ? { data: { id: name, state: 'running' }, error: null } : { data: null, error: 'Could not confirm the new run. Refresh Runs before trying again.' }
}
export async function getRunStatus(name: string): Promise<Result<RunStatus>> {
  const result = await request<unknown>(`/api/runs/${encodeURIComponent(name)}/status`)
  return result.error ? { data: null, error: result.error } : object(result.data) && ['running', 'done', 'failed'].includes(String(result.data.state)) && (result.data.error == null || typeof result.data.error === 'string') ? { data: result.data as unknown as RunStatus, error: null } : { data: null, error: 'The run status could not be read. Please retry.' }
}
/** Poll without overlapping calls; cleanup also discards an in-flight response. */
export function pollRun(name: string, changed: (status: RunStatus) => void, error: (text: string) => void): () => void {
  let active = true
  let timer: ReturnType<typeof setTimeout>
  const poll = async () => {
    const result = await getRunStatus(name)
    if (!active) return
    if (result.error) error(result.error)
    else if (result.data) changed(result.data)
    if (result.error || result.data?.state === 'running') timer = setTimeout(poll, 3000)
  }
  timer = setTimeout(poll, 3000)
  return () => { active = false; clearTimeout(timer) }
}

/** Like request, but a refused call returns the server's own reason ("file is not a PDF"). */
async function send<T>(url: string, init: RequestInit): Promise<Result<T>> {
  try {
    const response = await fetch(url, init)
    const body: unknown = await response.json().catch(() => null)
    if (response.ok) return { data: body as T, error: null }
    const reason = object(body) && typeof body.error === 'string' ? body.error : `HTTP ${response.status}`
    return { data: null, error: `${reason.charAt(0).toUpperCase()}${reason.slice(1)}.`.replace(/\.\.$/, '.') }
  } catch { return { data: null, error: message } }
}
/** Moves an upload no run uses to the server's trash; a file a run uses is kept (409). */
export async function removeUpload(project: string, file: string): Promise<Result<{ removed: string }>> {
  return send(`/api/uploads/${encodeURIComponent(project)}/${encodeURIComponent(file)}`, { method: 'DELETE' })
}
export interface UploadResult { file: string; name: string; pages: number; empty_pages: number[] }
export async function uploadPdf(project: string, file: File): Promise<Result<UploadResult>> {
  const result = await send<unknown>(`/api/uploads/${encodeURIComponent(project)}/${encodeURIComponent(file.name)}`,
    { method: 'PUT', headers: { 'Content-Type': 'application/pdf' }, body: file })
  if (result.error) return { data: null, error: result.error }
  const data = result.data
  return object(data) && typeof data.file === 'string' && typeof data.name === 'string' && count(data.pages) && Array.isArray(data.empty_pages)
    ? { data: data as unknown as UploadResult, error: null } : { data: null, error: 'The upload could not be confirmed. Please retry.' }
}
export async function startProject(project: string, name: string, manifest: Record<string, unknown>): Promise<Result<{ id: string }>> {
  const result = await send<unknown>(`/api/uploads/${encodeURIComponent(project)}/run`,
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
