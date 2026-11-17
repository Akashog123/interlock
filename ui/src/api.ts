import type { Config, Review, RunData, SavedRun, Step } from './types.ts'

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
const interfaceResult = (value: unknown) => object(value) && ['fault_duty', 'voltage_match', 'secondary_protection', 'ups_bypass', 'chiller_feeder'].includes(String(value.rule)) && typeof value.from_package === 'string' && typeof value.to_package === 'string' && ['PASS', 'INVESTIGATE', 'INDETERMINATE'].includes(String(value.state)) && rows(value.inputs, input) && typeof value.calc === 'string' && ['result', 'limit', 'margin_pct'].every(key => value[key] == null || finite(value[key])) && strings(value.assumptions) && strings(value.needs) && typeof value.action === 'string'
const review = (value: unknown) => object(value) && typeof value.key === 'string' && ['accept', 'override', 'resolve', 'reopen'].includes(String(value.decision)) && typeof value.time === 'string' && Number.isFinite(Date.parse(value.time)) && typeof value.note === 'string' && typeof value.reviewer === 'string'
const packageRecord = (value: unknown) => value == null || (object(value) && typeof value.package === 'string' && typeof value.type === 'string' && typeof value.doc === 'string')
function validStep(key: string, value: unknown): boolean {
  if (key === 'bids') return rows(value, row => object(row) && typeof row.bidder === 'string' && typeof row.doc === 'string' && rows(row.qualifications, cite) && (row.price == null || (object(row.price) && finite(row.price.value) && typeof row.price.unit === 'string' && cite(row.price.cite))))
  if (!object(value)) return false
  if (typeof value.error === 'string' && value.error.trim()) return true
  if (!object(value.run) || typeof value.run.tool !== 'string') return false
  if (key === 'extract') return rows(value.requirements, row => cite(row) && object(row) && typeof row.id === 'string' && typeof row.parameter === 'string') && object(value.coverage) && finite(value.coverage.units) && finite(value.coverage.accounted) && strings(value.needs_human) && typeof value.doc === 'string'
  if (key.startsWith('package_') || key.startsWith('submittal_')) return typeof value.doc === 'string' && rows(value.findings, finding) && strings(value.needs_human) && packageRecord(value.package)
  if (key.startsWith('changes')) return rows(value.rerun, interfaceResult) && strings(value.untouched) && strings(value.needs_human)
  if (key === 'interfaces') return rows(value.results, interfaceResult) && (value.study_update_request == null || typeof value.study_update_request === 'string')
  if (key === 'dates') return rows(value.results, row => object(row) && typeof row.item === 'string' && finite(row.spare_days_min) && finite(row.spare_days_max) && ['on_track', 'at_risk', 'past_order_by'].includes(String(row.state)))
  if (key === 'level') return rows(value.rows, row => object(row) && typeof row.requirement_id === 'string' && typeof row.shared_gap === 'boolean' && rows(row.cells, cell => object(cell) && typeof cell.bidder === 'string' && finding(cell.finding))) && (value.award == null || (object(value.award) && ['recommend', 'needs_human'].includes(String(value.award.state)) && (value.award.bidder == null || typeof value.award.bidder === 'string') && strings(value.award.reasons) && strings(value.award.open_items)))
  return false
}
/** Keep malformed blocks local so the rest of a saved run can still be reviewed. */
export async function getRun(id: string): Promise<Result<RunData>> {
  const result = await request<unknown>(`/api/runs/${encodeURIComponent(id)}`)
  if (result.error) return { data: null, error: result.error }
  const data = result.data
  if (!object(data) || !object(data.summary) || !object(data.steps) || !rows(data.reviews, review) || !['cost_usd', 'seconds'].every(key => data.summary && object(data.summary) && (data.summary[key] == null || finite(data.summary[key])))) return { data: null, error: 'This run has an unreadable structure. Please retry.' }
  const steps = Object.fromEntries(Object.entries(data.steps).map(([key, value]) => [key, validStep(key, value) && !(object(value) && value.error) ? value : { error: object(value) && typeof value.error === 'string' && value.error.trim() ? value.error : 'This step could not be read. Please retry.', findings: [], results: [], rerun: [], untouched: [], needs_human: [], doc: '', run: { tool: key } }])) as Record<string, Step>
  return { data: { id, summary: data.summary, steps, reviews: data.reviews as Review[] }, error: null }
}
export async function getRuns(): Promise<Result<SavedRun[]>> {
  const result = await request<unknown>('/api/runs')
  return result.error ? { data: null, error: result.error } : Array.isArray(result.data) && result.data.every(row => object(row) && typeof row.id === 'string' && typeof row.project === 'string') ? { data: result.data as SavedRun[], error: null } : { data: null, error: 'The run list could not be read. Please retry.' }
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
