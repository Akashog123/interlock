/** Owns pure views derived from immutable run snapshots. */
import { statuses } from '../lib/status.ts'
import { stamp } from './project.ts'
import { href } from '../state/router.ts'
import { recoveryStepKey, verdicts } from './types.ts'
export { verdicts }
import type { Bid, Change, ChangeResult, Cite, DateResult, DateRun, ExtractResult, Finding, InterfaceResult, InterfaceRun, LedgerRow, LevelResult, Review, RunData, ScheduleRow, ScheduleStep, Step, SubmittalResult, Summary, ToolStep, Verdict, TraceRecord, Config, ScoreMetric, SavedRun } from './types.ts'

const problemOrder: Record<Verdict, number> = { deviates: 0, missing: 1, needs_human: 2, complies: 3 }
/** Problems first (deviates, missing, needs a person), then complies; requirement order kept within each.
 * One deviation is not buried under a long run of compliant rows. */
export function problemsFirst<T extends { verdict: Verdict }>(findings: T[]): T[] {
  return [...findings].sort((a, b) => problemOrder[a.verdict] - problemOrder[b.verdict])
}
const ruleNames = { fault_duty: 'Fault duty', voltage_match: 'Voltage match', secondary_protection: 'Secondary protection', ups_bypass: 'UPS bypass', chiller_feeder: 'Chiller feeder', generator_ats: 'Generator to transfer switch', ground_fault: 'Ground-fault protection', not_screened: 'Not screened' }
/** One vocabulary for parameters and rule names across the review workspace. */
export function label(parameter: string): string {
  const names: Record<string, string> = { ...ruleNames, ats: 'transfer switch', ampere_a: 'Continuous rating', wcr_ka: 'Withstand and closing rating', gfp: 'Ground-fault protection', secondary_ln_v: 'Secondary line-to-neutral voltage', subtransient_x_pct: 'Subtransient reactance', sccr_ka: 'Short-circuit rating', kva: 'Capacity', kva_rating: 'Capacity', impedance_pct: 'Impedance', impedance_min_pct: 'Guaranteed minimum impedance', secondary_v: 'Secondary voltage', primary_v: 'Primary voltage', voltage_v: 'Voltage', main_breaker_a: 'Main breaker', phases: 'Phases', wires: 'Wires', hz: 'Frequency', mca_a: 'Minimum circuit ampacity', mocp_a: 'Maximum overcurrent protection', ampacity_a: 'Conductor ampacity', ocpd_a: 'Feeder breaker', fault_mva: 'Utility fault level', voltage_tol_pct: 'Voltage tolerance' }
  if (names[parameter]) return names[parameter]
  const units: Record<string, string> = { pct: '%', kva: 'kVA', kv: 'kV', ka: 'kA', hz: 'Hz', v: 'V', a: 'A', db: 'dB', mva: 'MVA', c: '°C' }
  return parameter.split('_').map((word, index) => units[word] ?? (index === 0 ? word.charAt(0).toUpperCase() + word.slice(1) : word)).join(' ')
}
export function fileName(path: string): string {
  const name = path.split(/[\\/]/).pop() || 'Unknown document'
  return name.includes('.') || name === 'Unknown document' ? name : `${name}.pdf`
}
/** Keep change badges in sentence case with one separator before the requirement flag. */
export function changeClassLabel(change: Pick<Change, 'class' | 'requirement'>): string {
  const names = { layout: 'Layout', value: 'Value', wording: 'Wording' }
  return names[change.class] + (change.requirement ? ' · requirement' : '')
}
export const number = (value: number | null | undefined) => value == null || !Number.isFinite(value) ? '—' : new Intl.NumberFormat('en', { maximumFractionDigits: 2 }).format(value)
export const signed = (value: number | null | undefined) => value == null ? '—' : `${value < 0 ? '−' : '+'}${number(Math.abs(value))}`
export const interfaceKey = (row: InterfaceResult) => `${row.rule}:${row.from_package}->${row.to_package}`
export const stepError = (step: Step | undefined) => step && 'error' in step ? step.error : null
const isTool = (key: string) => key !== 'reverify' && key !== 'scorecard'
/** Proof files describe the run; they are not additional tool calls or diagnostics.
 * Equivalents is library evidence on Schedule. It is not a review error, and its package field is a name. */
const reviewTool = (key: string) => isTool(key) && !recoveryStepKey(key) && key !== 'equivalents'
export function toolSteps(steps: RunData['steps']): [string, ToolStep][] {
  // schedule.json is rows joined onto dates, not a tool call. A failed read still surfaces as an error.
  // Substitute checks stay off the review queue. Their cost is counted separately in pricedSteps.
  // Equivalents stays off this queue too, so a library sheet is not an error and not a project package.
  return Object.entries(steps).filter(([key, step]) => reviewTool(key) && !(key === 'schedule' && !stepError(step))) as [string, ToolStep][]
}
/** Review tools plus substitute checks, so a live recovery call is part of cost and replay. */
function pricedSteps(steps: RunData['steps']): [string, ToolStep][] {
  const priced = toolSteps(steps)
  for (const [key, step] of Object.entries(steps)) {
    if (recoveryStepKey(key) && !Array.isArray(step)) priced.push([key, step as ToolStep])
  }
  return priced
}
export const findingKey = (step: string, id: string) => step.startsWith('level:') ? `${step}:${id}` : `finding:${step}:${id}`
const sameFinding = (a: Finding, b: Finding) => JSON.stringify(a) === JSON.stringify(b)
export const latestReview = (reviews: Review[], key: string) => reviews.filter(review => review.key === key).sort((a, b) => Date.parse(a.time) - Date.parse(b.time)).at(-1)

/** Count actual findings; summary totals are never a second source of truth. */
export function verdictCounts(rows: Finding[]): Record<Verdict, number> {
  const counts = { complies: 0, deviates: 0, missing: 0, needs_human: 0 }
  for (const row of rows) counts[row.verdict]++
  return counts
}
export function submittals(run: RunData) {
  return toolSteps(run.steps).filter(([key]) => key.startsWith('submittal_')).map(([step, value]) => ({ step, data: value as SubmittalResult }))
}
function documentRows(run: RunData) {
  return submittals(run).map(({ step, data }) => ({ step, data, name: data.package?.package ?? 'Unassigned', type: data.package?.type ?? 'other', doc: data.doc, requirements: data.findings.length, counts: verdictCounts(data.findings) }))
}
/** Bids and superseded revisions remain inspectable in Compliance, not package rows. */
export function packages(run: RunData) {
  const bidDocs = new Set([...bidsOf(run).map(bid => bid.doc), ...((levelOf(run))?.rows ?? []).flatMap(row => row.cells.map(cell => cell.finding.doc))])
  const documents = documentRows(run).filter(row => row.data.package && !bidDocs.has(row.doc))
  const current = new Map<string, typeof documents[number] & { replaces?: string }>()
  for (const row of documents) if (!current.has(row.name)) current.set(row.name, row)
  for (const [step, change] of changeSteps(run)) {
    const source = revisionSource(run, step)
    // A substitution's ratings stand even when its text is a new document (the diff then goes to a person).
    if (!source?.package || change.error) continue
    const next = documents.find(row => row.name === source.package && fileName(row.doc) === fileName(source.new))
    if (next) current.set(next.name, { ...next, replaces: fileName(source.old) })
  }
  return [...current.values()]
}
function revisionSource(run: RunData, step: string) {
  const index = Number(step.slice(8))
  return run.revisions?.[index] ?? run.summary.revisions?.[index]
}
function changeSteps(run: RunData): [string, ChangeResult][] {
  // The aggregate repeats the individual changes; consume it only as a fallback.
  const entries = toolSteps(run.steps).filter(([key]) => /^changes_\d+$/.test(key)).sort(([a], [b]) => Number(a.slice(8)) - Number(b.slice(8)))
  return (entries.length ? entries : toolSteps(run.steps).filter(([key]) => key === 'changes')) as [string, ChangeResult][]
}
export type MapResult = InterfaceResult & { revision: string; rerun: boolean }
/** Replace by rule and direction, preserving unaffected results and their order. */
function deriveInterfaces(run: RunData, throughRevision?: string): MapResult[] {
  const initial = (run.steps.interfaces as InterfaceRun | undefined)?.results ?? []
  const rows = new Map(initial.map(row => [interfaceKey(row), { ...row, revision: '', rerun: false }]))
  const entries = changeSteps(run)
  const last = entries.findIndex(([key]) => key === throughRevision)
  for (const [, change] of last < 0 ? entries : entries.slice(0, last + 1)) {
    if (change.error) continue  // re-runs come from package snapshots, valid whatever the text diff found
    for (const key of change.untouched ?? []) {
      const row = rows.get(key)
      if (row) rows.set(key, { ...row, revision: row.rerun ? `${row.revision}; unchanged after revision` : 'unchanged after revision' })
    }
    for (const row of change.rerun ?? []) {
      const previous = rows.get(interfaceKey(row))
      const changedDoc = row.inputs.find(input => !previous?.inputs.some(old => old.package === input.package && old.cite.doc === input.cite.doc))?.cite.doc
      rows.set(interfaceKey(row), { ...row, rerun: true, revision: changedDoc ? `re-run after ${fileName(changedDoc)}` : 're-run after revision' })
    }
  }
  // The latest view uses the screens taken again on the current packages after a revision (current
  // citations), keeping the chain's "re-run" / "unchanged" labels. Same rule as review.latest_interfaces.
  const current = run.steps.interfaces_current as InterfaceRun | undefined
  if (throughRevision === undefined && current?.results?.length && !current.error) {
    for (const row of current.results) {
      const chained = rows.get(interfaceKey(row))
      rows.set(interfaceKey(row), { ...row, revision: chained?.revision ?? '', rerun: chained?.rerun ?? false })
    }
  }
  return [...rows.values()].map(row => row.inputs.some(input => !input.cite.verified) ? { ...row, state: 'INDETERMINATE', result: null, limit: null, margin_pct: null, calc: '', action: 'Confirm unverified inputs before using this screening.', needs: [...row.needs, 'One or more input quotes have not been verified.'] } : row)
}
export interface OpenItem { key: string; title: string; text: string; where: string; tool: string; reason: string; needs: string[]; priority: number; owner: string; evidence_needed: string; release_consequence: string; cite?: Cite; doc?: string; step?: string; requirement?: string; pkg?: string; review?: Review }
type RouteRow = { unpriced?: string; verdict?: Verdict; submit_by?: string | null; state?: string; order_by_latest?: string | null; from_package?: string; to_package?: string; bidder?: string; package?: string; requirement_quote?: string }
function route(item: Pick<OpenItem, 'tool' | 'where' | 'reason'>, row?: RouteRow): Pick<OpenItem, 'owner' | 'evidence_needed' | 'release_consequence'> {
  const { tool, where } = item
  let owner = 'engineer', evidence_needed = '', release_consequence = ''
  const verdict = row?.verdict ?? ''
  if (tool === 'Dates') {
    owner = 'buyer'
    evidence_needed = 'supplier-confirmed lead time'
    // The action names order_by_latest. A recording without that field keeps order-by submit_by.
    const latest = row?.order_by_latest
    if (latest) {
      if (row?.state === 'at_risk') release_consequence = `submit by ${latest}`
      else if (row?.state === 'past_order_by') release_consequence = `order-by date passed (${latest})`
    } else if (row?.submit_by) release_consequence = `order-by ${row.submit_by}`
  } else if (tool === 'Recovery') {
    const prefix = item.reason.split(':', 1)[0]
    owner = prefix === 'Supplier' || prefix === 'Engineer' || prefix === 'Buyer' ? prefix.toLowerCase() : 'buyer'
  } else if (tool === 'Bids' && where === 'Award') {
    // An unpriced add-back on the lowest bid needs the supplier's firm price; other award holds are the buyer's.
    owner = row?.unpriced ? 'supplier' : 'buyer'
    if (row?.unpriced) evidence_needed = `firm price for ${row.unpriced}`
    release_consequence = 'award held'
  } else if (tool === 'Interfaces') {
    evidence_needed = 'fault study / coordination study confirming inputs'
    if (row?.from_package && row?.to_package) release_consequence = `blocks release of ${row.from_package}→${row.to_package}`
  } else if (tool === 'Compliance' || tool === 'Bids') {
    if (verdict === 'missing') {
      owner = 'supplier'
      const quote = row?.requirement_quote?.trim()
      if (quote) evidence_needed = `document page showing ${quote}`
    } else if (verdict === 'deviates') evidence_needed = 'accept or reject deviation; supplier deviation statement'
    const pkg = row?.package?.trim()
    const bidder = row?.bidder?.trim()
    if (tool === 'Compliance' && pkg) release_consequence = `blocks submittal approval for ${pkg}`
    else if (tool === 'Bids' && ['missing', 'deviates'].includes(verdict) && bidder) release_consequence = `blocks award to ${bidder}`
  }
  return { owner, evidence_needed, release_consequence }
}
/** The unpriced items an award hold names, when the hold is a ledger break-even line. */
function unpriced(text: string, ledger: LedgerRow[]): string {
  for (const row of ledger) {
    const items = (row.unknown_items ?? []).join(', ')
    if (items && (text.startsWith(`${row.bidder} stays lowest while ${items} total at most `) || text.startsWith(`${row.bidder}: ${items} not priced`))) return items
  }
  return ''
}
/** Decisions only, ordered by consequence; diagnostic notes belong on Runs. */
function deriveReviewItems(run: RunData): OpenItem[] {
  const items = new Map<string, OpenItem>()
  const findingGroups = new Map<string, string>()
  const add = (item: OpenItem) => items.set(item.key, item)
  const need = (key: string, title: string, text: string, where: string, tool: string, priority: number, extra: Partial<OpenItem> = {}, routeRow?: RouteRow) => {
    const routed = route({ tool, where, reason: text }, routeRow)
    add({ key, title, text, reason: text, needs: [text], where, tool, priority, ...routed, ...extra })
  }
  const extract = run.steps.extract as ExtractResult | undefined
  const findingItem = (row: Finding, key: string, tool: string, step?: string, pkg?: string, supplier?: string) => {
    const actions = (row.needs ?? []).filter(action => action.trim())
    if (!['deviates', 'needs_human'].includes(row.verdict) && !(row.verdict === 'missing' && actions.length)) return
    const requirement = extract?.requirements?.find(item => item.id === row.requirement_id)
    const bidder = supplier || bidsOf(run).find(bid => bid.doc === row.doc)?.bidder
    findingGroups.set(key, JSON.stringify([bidder ? 'bidder' : 'document', bidder || row.doc || '', row.requirement_id || '']))
    const subject = bidder ? `Bid ${bidder}` : pkg ?? fileName(row.doc)
    const value = row.evidence?.verified && row.evidence.value != null ? `${row.evidence.value}${row.evidence.unit ? ` ${row.evidence.unit}` : ''}` : ''
    // "sound level dB 66 dB" reads twice: drop a trailing unit word when the value prints that unit.
    const named = requirement ? label(requirement.parameter) : 'Supplier response'
    const unit = value ? row.evidence?.unit : undefined
    const parameter = unit && named.endsWith(` ${unit}`) ? named.slice(0, -unit.length - 1) : named
    const operators = { '=': '=', '>=': '≥', '<=': '≤', range: '', standard: '', text: '' }
    const required = requirement?.verified && requirement.value != null ? `, required ${operators[requirement.operator]} ${requirement.value}${requirement.operator === 'range' ? `–${requirement.value_max ?? '?'}` : ''}${requirement.unit ? ` ${requirement.unit}` : ''}` : ''
    const title = `${subject}: ${parameter.charAt(0).toLowerCase() + parameter.slice(1)}${value ? ` ${value}${required}` : ` · ${statuses[row.verdict].label}`}`
    const reqQuote = requirement?.quote
    need(key, title, title, `${fileName(row.doc)} · ${row.requirement_id}`, tool, tool === 'Compliance' ? (row.verdict === 'deviates' ? 1 : 5) : 3, { reason: row.reason, cite: row.evidence ?? undefined, needs: actions.length ? actions : ['Confirm the supplier response against the requirement.'], step, pkg, requirement: row.requirement_id }, { verdict: row.verdict, bidder, package: pkg, requirement_quote: reqQuote })
  }
  for (const { step, data } of submittals(run)) for (const row of data.findings) {
    findingItem(row, findingKey(step, row.requirement_id), 'Compliance', step, data.package?.package)
  }
  for (const row of latestInterfaces(run)) if (row.state !== 'PASS') {
    const title = `${label(row.rule)} ${row.from_package} → ${row.to_package}: ${row.rule === 'ground_fault' ? (row.state === 'INVESTIGATE' ? 'protection not provided on a main that needs it' : 'confirm protection on the main') : row.result == null || row.limit == null ? 'confirm screening inputs' : `${number(row.result)}${interfaceUnit(row.rule) === 'kA' ? ' kA' : ''} against a ${number(row.limit)}${interfaceUnit(row.rule) === 'kA' ? ' kA rating' : ' limit'}`}`
    need(`interface:${interfaceKey(row)}`, title, title, `${row.from_package} → ${row.to_package}`, 'Interfaces', 0, { reason: row.action || row.needs.join('; ') || 'Confirm the screening inputs.', cite: row.inputs.find(input => input.cite.verified)?.cite, needs: row.needs.length ? row.needs : [row.action || 'Ask the engineer to review this connection and its calculation.'] }, { from_package: row.from_package, to_package: row.to_package })
  }
  for (const [step, data] of changeSteps(run)) {
    if (data.error) continue
    const source = revisionSource(run, step)
    const where = source ? `${fileName(source.old)} → ${fileName(source.new)}` : 'Document revision'
    if (data.addendum_like || !data.same_document) need(`${step}:handoff`, data.addendum_like ? 'Confirm addendum instructions' : 'Confirm the revision documents', data.needs_human?.join('; ') || 'Confirm these documents before applying the revision.', where, 'Changes', 4, { step })
    for (const row of data.repointed ?? []) if (row.status === 'stale') {
      const requirement = extract?.requirements.find(item => item.id === row.id)
      const title = `Recheck ${requirement ? label(requirement.parameter).toLowerCase() : 'changed requirement'} after revision`
      need(`${step}:stale:${row.id}`, title, 'The previously cited text changed; review the current document.', where, 'Changes', 4, { step })
    }
  }
  const level = levelOf(run)
  const awardNotes = level?.award?.state === 'needs_human' ? level.award.open_items : []
  const extractionNotes = new Set([...(extract?.needs_human ?? []), ...(extract?.coverage?.unaccounted ?? []).map(unit => `text unit ${unit} was not accounted for`)])
  for (const note of extractionNotes) {
    const key = `${awardNotes.includes(note) ? 'award' : 'extract'}:${encodeURIComponent(note)}`
    need(key, 'Confirm specification coverage', note, extract?.doc ? fileName(extract.doc) : '', 'Extraction', 6, { doc: extract?.doc })
  }
  for (const text of awardNotes) if (!extractionNotes.has(text)) need(`award:${encodeURIComponent(text)}`, `Award: ${text}`, text, 'Award', 'Bids', 3, {}, { unpriced: unpriced(text, level?.award?.ledger ?? []) })
  for (const row of level?.rows ?? []) for (const cell of row.cells) {
    const finding = cell.finding
    const submitted = submittals(run).find(({ data }) => data.findings.some(item => sameFinding(item, finding)))
    if (!submitted) findingItem(finding, `level:${cell.bidder}:${finding.requirement_id}`, 'Bids', `level:${cell.bidder}`, undefined, cell.bidder)
  }
  for (const row of scheduleRows(run)) if (row.state !== 'on_track') need(`dates:${row.item}`, `${row.item}: ${row.action || 'not computed'}`, row.action || 'not computed', row.item, 'Dates', 2, {}, { submit_by: row.submit_by, state: row.state, order_by_latest: row.order_by_latest })
  const recovery = (run.steps.dates as DateRun | undefined)?.recovery
  if (recovery?.state === 'needs_human') for (const text of Array.isArray(recovery.open_items) ? recovery.open_items : []) {
    if (typeof text !== 'string' || !text) continue
    need(`recovery:${encodeURIComponent(text)}`, `Recovery: ${text}`, text, 'Recovery', 'Recovery', 2)
  }
  const groups = new Map<string, OpenItem[]>()
  for (const item of items.values()) {
    const group = findingGroups.get(item.key) ?? item.key
    const rows = groups.get(group) ?? []
    rows.push(item)
    groups.set(group, rows)
  }
  return [...groups.values()].sort((a, b) => Math.min(...a.map(item => item.priority)) - Math.min(...b.map(item => item.priority))).flat()
}
const interfaceCache = new WeakMap<RunData, { signature: string; revisions: Map<string | undefined, MapResult[]> }>()
const reviewCache = new WeakMap<RunData, { signature: string; items: OpenItem[] }>()
/** Reuse heavy comparisons while also honoring callers that edit a saved snapshot in place. */
export function latestInterfaces(run: RunData, throughRevision?: string): MapResult[] {
  const signature = JSON.stringify([run.steps.interfaces, run.steps.interfaces_current, changeSteps(run)])
  let cache = interfaceCache.get(run)
  if (!cache || cache.signature !== signature) {
    cache = { signature, revisions: new Map() }
    interfaceCache.set(run, cache)
  }
  let rows = cache.revisions.get(throughRevision)
  if (!rows) { rows = deriveInterfaces(run, throughRevision); cache.revisions.set(throughRevision, rows) }
  return rows
}
export function reviewItems(run: RunData): OpenItem[] {
  const signature = JSON.stringify([run.steps, run.revisions, run.summary.revisions])
  let cache = reviewCache.get(run)
  if (!cache || cache.signature !== signature) {
    cache = { signature, items: deriveReviewItems(run) }
    reviewCache.set(run, cache)
  }
  return cache.items.map(item => ({ ...item, review: latestReview(run.reviews, item.key) }))
}
export const openItems = (run: RunData) => reviewItems(run).filter(item => item.review?.decision !== 'resolve')
/** Keep step diagnostics available without turning them into procurement decisions. */
export function runNotes(run: RunData) {
  const individual = changeSteps(run).map(([step]) => step)
  return toolSteps(run.steps).flatMap(([step, data]) => {
    if (Array.isArray(data) || (step.startsWith('changes') && !individual.includes(step))) return []
    const notes = 'needs_human' in data && !(step.startsWith('changes') && ('addendum_like' in data && (data.addendum_like || !data.same_document))) ? data.needs_human : []
    return notes.length ? [{ step, notes: notes.map(note => note.replace(/^([a-z][a-z0-9]*(?:_[a-z0-9]+)*):/, (match, parameter: string) =>
      // Single words only when they are a known parameter (gfp), so ordinary prefixes like "note:" stay as written.
      parameter.includes('_') || label(parameter) !== parameter.charAt(0).toUpperCase() + parameter.slice(1) ? `${label(parameter)}:` : match)) }] : []
  })
}
export function projectFinding(run: RunData): string {
  if (!toolSteps(run.steps).length) return 'No review results in this run.'
  const interfaces = latestInterfaces(run)
  const investigate = interfaces.filter(row => row.state === 'INVESTIGATE')
  const deviations = packages(run).reduce((sum, row) => sum + row.counts.deviates, 0)
  const award = (levelOf(run))?.award
  return [investigate.length ? `${investigate.length} interface${investigate.length === 1 ? ' needs' : 's need'} a ${investigate.every(row => row.rule === 'fault_duty') ? 'fault-study update' : 'review'}` : !interfaces.length ? 'No interface results available' : interfaces.some(row => row.state === 'INDETERMINATE') ? 'Interface screening needs a person' : 'No interfaces awaiting investigation', `${deviations} deviation${deviations === 1 ? '' : 's'}`, award?.state === 'recommend' && award.bidder ? `award recommended: ${award.bidder}` : 'award awaiting review'].join(' · ')
}
export function studyRequest(run: RunData, throughRevision?: string): string {
  const current = latestInterfaces(run, throughRevision)
  if (!current.some(row => row.state === 'INVESTIGATE') || current.some(row => row.inputs.some(input => !input.cite.verified))) return ''
  const entries = changeSteps(run)
  const revision = throughRevision ? entries.find(([key]) => key === throughRevision) : entries.at(-1)
  if (revision) return revision[1].error ? '' : revision[1].study_update_request ?? ''
  return (run.steps.interfaces as InterfaceRun | undefined)?.study_update_request ?? ''
}

/** Revision indices follow manifest order; source names require API metadata. */
export function revisions(run: RunData) {
  return changeSteps(run).map(([key, data]) => {
    const source = revisionSource(run, key)
    return { key, data, old: source ? fileName(source.old) : null, new: source ? fileName(source.new) : null,
      counts: [plural(data.changes?.length ?? 0, 'change'), `${plural(data.repointed?.filter(row => row.status === 'stale').length ?? 0, 'finding')} stale`, `${plural(data.rerun?.length ?? 0, 'screen')} re-run`, `${data.untouched?.length ?? 0} proved unchanged`].join(' · ') }
  })
}
const plural = (count: number, noun: string) => `${count} ${noun}${count === 1 ? '' : 's'}`
export interface DiffWord { kind: 'same' | 'removed' | 'added'; text: string }
/** LCS preserves repeated words and marks whole insertions/deletions as well. */
export function wordDiff(change: Change): DiffWord[] {
  const split = (text: string) => text.match(/\S+/g) ?? []
  const old = split(change.old?.text ?? change.removed_words)
  const next = split(change.new?.text ?? change.added_words)
  // Limit: one million LCS cells, use linear-space diff if long clauses need finer marks.
  if (old.length * next.length > 1_000_000) return [...old.map(text => ({ kind: 'removed' as const, text })), ...next.map(text => ({ kind: 'added' as const, text }))]
  const lengths = Array.from({ length: old.length + 1 }, () => new Uint32Array(next.length + 1))
  for (let i = old.length - 1; i >= 0; i--) for (let j = next.length - 1; j >= 0; j--) lengths[i][j] = old[i] === next[j] ? lengths[i + 1][j + 1] + 1 : Math.max(lengths[i + 1][j], lengths[i][j + 1])
  const result: DiffWord[] = []
  let i = 0, j = 0
  while (i < old.length || j < next.length) {
    if (i < old.length && j < next.length && old[i] === next[j]) { result.push({ kind: 'same', text: old[i++] }); j++ }
    else if (i < old.length && (j === next.length || lengths[i + 1][j] >= lengths[i][j + 1])) result.push({ kind: 'removed', text: old[i++] })
    else result.push({ kind: 'added', text: next[j++] })
  }
  return result
}
export function findingTarget(run: RunData, finding: Finding): Record<string, string> {
  const submitted = submittals(run).find(({ data }) => data.doc === finding.doc && data.findings.some(row => sameFinding(row, finding)))
  const cell = (levelOf(run))?.rows.flatMap(row => row.cells).find(cell => sameFinding(cell.finding, finding))
  return submitted ? { step: submitted.step, pkg: submitted.data.package?.package ?? '', req: finding.requirement_id } : { step: `level:${cell?.bidder ?? ''}`, req: finding.requirement_id }
}
/** A level-only saved run still has findings that Compliance can inspect. */
export function complianceRows(run: RunData) {
  const submitted = documentRows(run)
  const rows = [...submitted]
  const level = levelOf(run)
  for (const bidder of bidMatrix(run).bidders) {
    const findings = (level?.rows ?? []).flatMap(row => row.cells.filter(cell => cell.bidder === bidder).map(cell => cell.finding))
    if (!findings.length || findings.every(finding => submitted.some(row => row.data.findings.some(saved => sameFinding(saved, finding))))) continue
    const data: SubmittalResult = { doc: findings[0].doc, package: null, findings, counts: verdictCounts(findings), needs_human: [], run: level!.run, error: null }
    rows.push({ step: `level:${bidder}`, data, name: `Bidder ${bidder}`, type: 'other', doc: data.doc, requirements: findings.length, counts: data.counts as Record<Verdict, number> })
  }
  return rows
}
export function bidMatrix(run: RunData) {
  const level = levelOf(run)
  const bids = bidsOf(run)
  const bidders = [...new Set([...bids.map(row => row.bidder), ...(level?.rows ?? []).flatMap(row => row.cells.map(cell => cell.bidder))])]
  const docs = new Set([...bids.map(bid => bid.doc), ...(level?.rows ?? []).flatMap(row => row.cells.map(cell => cell.finding.doc))])
  const packageNames = [...new Set(submittals(run).flatMap(({ data }) => docs.has(data.doc) && data.package ? [data.package.package] : []))]
  const requirements = (run.steps.extract as ExtractResult | undefined)?.requirements ?? []
  return { bidders, packageNames, rows: (level?.rows ?? []).map(row => ({ ...row, requirement: requirements.find(req => req.id === row.requirement_id), difference: row.shared_gap || bidders.some(bidder => row.cells.find(cell => cell.bidder === bidder)?.finding.verdict !== 'complies') })) }
}
/** Different printed units get separate scales; unverified prices never enter a chart. */
export function priceGroups(run: RunData) {
  const bids = bidsOf(run)
  const groups = new Map<string, Bid[]>()
  const unpriced: Bid[] = []
  const currencies = new Set(Intl.supportedValuesOf('currency'))
  for (const bid of bids) {
    if (!bid.price?.cite.verified || !Number.isFinite(bid.price.value) || bid.price.value < 0 || !currencies.has(bid.price.unit)) { unpriced.push(bid); continue }
    groups.set(bid.price.unit, [...(groups.get(bid.price.unit) ?? []), bid])
  }
  return { groups: [...groups].map(([unit, rows]) => ({ unit, bids: rows.sort((a, b) => a.price!.value - b.price!.value) })), unpriced }
}
/** Resolve reason citations only against evidence already verified in the run. */
export function reasonParts(run: RunData, text: string): { text: string; cite?: Cite }[] {
  const bids = bidsOf(run)
  const level = levelOf(run)
  const cites = [...bids.flatMap(bid => [bid.price?.cite, bid.lead_time?.cite, ...bid.qualifications]), ...(level?.rows ?? []).flatMap(row => row.cells.map(cell => cell.finding.evidence)), ...submittals(run).flatMap(row => row.data.findings.map(finding => finding.evidence))].filter((cite): cite is Cite => !!cite && cite.verified)
  const docs = [...bids.map(bid => bid.doc), ...submittals(run).map(row => row.data.doc), ...(level?.rows ?? []).flatMap(row => row.cells.map(cell => cell.finding.doc)), ...cites.map(cite => cite.doc)].map(doc => doc.replaceAll('\\', '/'))
  const parts: { text: string; cite?: Cite }[] = []
  let end = 0
  for (const match of text.matchAll(/\(((?:[^()]|\([^()]*\))+?) p(\d+): "(.*?)"\)/gs)) {
    if (match.index! > end) parts.push({ text: text.slice(end, match.index) })
    const source = match[1].replaceAll('\\', '/')
    const hasPath = source.includes('/')
    const fullPaths = new Set(docs.filter(doc => doc.includes('/') && fileName(doc) === fileName(source)))
    const cite = !hasPath && fullPaths.size > 1 ? undefined : cites.find(cite => (hasPath ? cite.doc.replaceAll('\\', '/') === source : fileName(cite.doc) === fileName(source)) && cite.page === Number(match[2]) && cite.quote === match[3])
    parts.push({ text: '', cite: cite ?? { doc: match[1], page: Number(match[2]), quote: match[3], verified: false } })
    end = match.index! + match[0].length
  }
  if (end < text.length) parts.push({ text: text.slice(end) })
  return parts
}
/** Count saved calls once, excluding the combined changes envelope and repeated log ids. */
export function toolUsage(run: RunData) {
  const tools = new Map<string, { tool: string; calls: number; cost: number | null; costKnown: boolean; seconds: number | null; model: boolean; cached: boolean }>()
  const seen = new Set<string>()
  for (const [key, step] of pricedSteps(run.steps)) {
    if (Array.isArray(step) || !step.run || (key === 'changes' && changeSteps(run).some(([name]) => name !== 'changes'))) continue
    if (step.run.log_id && seen.has(step.run.log_id)) continue
    if (step.run.log_id) seen.add(step.run.log_id)
    const info = step.run
    if (!Number.isFinite(info.cost_usd) && !Number.isFinite(info.seconds) && !info.log_id) continue
    const row = tools.get(info.tool) ?? { tool: info.tool, calls: 0, cost: 0, costKnown: true, seconds: 0, model: false, cached: false }
    row.model = row.model || !!info.model
    row.cached = row.cached || info.cache_hits > 0
    row.calls++
    row.costKnown = row.costKnown && info.cost_known !== false
    row.cost = row.cost !== null && Number.isFinite(info.cost_usd) ? row.cost + info.cost_usd : null
    row.seconds = row.seconds !== null && Number.isFinite(info.seconds) ? row.seconds + info.seconds : null
    tools.set(info.tool, row)
  }
  return [...tools.values()]
}
function summaryIssues(summary: Summary) {
  return (summary.steps ?? []).filter(item => reviewTool(typeof item === 'string' ? item : item.step)).map(item => typeof item === 'string' ? { step: item, reason: item } : { step: item.step, reason: item.error || item.reason || (typeof item.skipped === 'string' ? item.skipped : item.skipped ? 'Step was skipped; no reason supplied.' : 'Step needs review.') })
}
export function runIssues(run: RunData) {
  const rows = new Map(summaryIssues(run.summary).map(row => [row.step, row]))
  for (const [key, step] of toolSteps(run.steps)) if (stepError(step) && !rows.has(key)) rows.set(key, { step: key, reason: stepError(step)! })
  return [...rows.values()]
}
export function errorCount(summary: Summary, steps: RunData['steps'] = {}) {
  const keys = new Set((summary.steps ?? []).filter(row => typeof row !== 'string' && reviewTool(row.step) && !!row.error).map(row => typeof row === 'string' ? row : row.step))
  for (const [key, step] of toolSteps(steps)) if (stepError(step) && key !== 'changes') keys.add(key)
  return keys.size
}
export const usd = (value: number | null | undefined) => value == null || !Number.isFinite(value) ? '—' : `USD ${value.toFixed(3)}`
export function updatedWords(value?: string) {
  if (!value || !Number.isFinite(Date.parse(value))) return '—'
  const date = new Date(value)
  const time = date.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
  return `${date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })}, ${time}`
}
export function projectName(summary: Summary, spec?: string): string {
  return summary.project?.trim() || (spec ? fileName(spec) : 'Project unavailable')
}
/** Zero cost alone is not evidence of replay: recorded answers must have been used. */
export function replayed(summary: Summary, steps: RunData['steps'] = {}): boolean {
  const modelRuns = pricedSteps(steps).flatMap(([, step]) => !Array.isArray(step) && step.run?.model ? [step.run] : [])
  return modelRuns.length ? modelRuns.every(info => info.cost_usd === 0) && modelRuns.some(info => info.cache_hits > 0) : summary.cost_usd === 0 && (summary.cache_hits ?? 0) > 0
}
export function runCost(summary: Summary & { cost_known?: boolean }, steps: RunData['steps'] = {}): string {
  if (summary.cost_known === false || pricedSteps(steps).some(([, step]) => !Array.isArray(step) && step.run?.cost_known === false)) return 'unknown (price not set)'
  const original = summary.original_cost_usd == null ? '' : ` · Recording: ${usd(summary.original_cost_usd)}`
  return replayed(summary, steps) ? `Replayed from recorded answers${original}` : usd(summary.cost_usd)
}
export function demoName(now = new Date()) {
  return `demo-${stamp(now, '-')}`
}
export const elapsed = (seconds: number) => `${Math.floor(seconds / 60)}m ${Math.floor(seconds % 60)}s`

/** One value label for map rows and calculation cards; absent numbers are explicit. */
export function interfaceValue(row: InterfaceResult): string {
  if (row.result == null || row.limit == null) {
    return row.state === 'INDETERMINATE' ? 'inputs missing' : 'no numeric limit'
  }
  const unit = interfaceUnit(row.rule)
  return `${number(row.result)} / ${number(row.limit)}${unit ? ` ${unit}` : ''}`
}

/** Only current-duty screens have a single shared engineering unit for their result and limit. */
export function interfaceUnit(rule: InterfaceResult['rule']): string {
  return ['fault_duty', 'generator_ats'].includes(rule) ? 'kA' : ''
}

/** Render canonical boolean inputs as answers; keep numbers and their printed units otherwise. */
export function inputValue(value: number, unit: string): string {
  if (unit === 'bool') {
    if (value === 0) return 'No'
    if (value === 1) return 'Yes'
    return 'Needs a person'
  }
  return unit === '%' ? `${number(value)}%` : `${number(value)} ${unit}`.trim()
}

/** Name the engineering screenings explicitly and agree the verb with the review count. */
export function interfaceFinding(count: number, total: number): string {
  const noun = total === 1 ? 'screening' : 'screenings'
  const verb = count === 1 ? 'needs' : 'need'
  return `${count} of ${total} interface ${noun} ${verb} an engineer's review · screening only, a person decides`
}

/** Use the same full project and date label in run options and their tooltip. */
export function runLabel(run: Summary & { updated?: string }): string {
  return `${projectName(run)}${run.updated ? ` · ${updatedWords(run.updated)}` : ''}`
}

const formulaStart = /^[=+\-@]/
/** A schedule activity that would be a spreadsheet formula is shown as text, with a leading apostrophe. */
export function escapedActivity(activity: string): string {
  return formulaStart.test(activity) ? `'${activity}` : activity
}

/** Substitute checks kept beside dates. The recovery card is the only place they are shown. */
function skipDetail(item: { skipped?: boolean | string; reason?: string; error?: string }): string {
  for (const value of [item.skipped, item.reason, item.error]) {
    if (typeof value === 'string' && value.trim()) return value
  }
  return ''
}
export function recoveryEvidence(run: RunData): string[] {
  const rank = (key: string) => key === 'recovery_joint_interfaces' ? Number.MAX_SAFE_INTEGER : Number(/^recovery_sub_(\d+)_/.exec(key)?.[1] ?? 0) * 2 + (key.endsWith('_interfaces') ? 1 : 0)
  const offerOf = (key: string) => /^recovery_sub_(\d+)_/.exec(key)?.[1]
  const checkedPackage = (offer: string) => {
    const step = run.steps[`recovery_sub_${offer}_check`]
    if (!step || Array.isArray(step) || stepError(step) || !('package' in step) || !step.package || typeof step.package !== 'object') return ''
    return step.package.package
  }
  const keys = new Set(Object.keys(run.steps).filter(recoveryStepKey))
  for (const item of run.summary.steps ?? []) {
    const step = typeof item === 'string' ? item : item.step
    if (recoveryStepKey(step)) keys.add(step)
  }
  // The joint re-screen replaces only substitute offers named in recovery.picks, not every package that was checked.
  const chosen = new Set<string>()
  const dates = run.steps.dates
  const plan = dates && !Array.isArray(dates) && 'recovery' in dates ? dates.recovery : undefined
  for (const pick of plan && Array.isArray(plan.picks) ? plan.picks : []) {
    const offer = typeof pick === 'string' ? /: substitute offer (\d+)$/.exec(pick)?.[1] : ''
    const name = offer ? checkedPackage(offer) : ''
    if (name) chosen.add(name)
  }
  const touches = (row: InterfaceResult, names: Set<string>) => names.has(row.from_package) || names.has(row.to_package)
  const lines: string[] = []
  for (const key of [...keys].sort((a, b) => rank(a) - rank(b))) {
    const step = run.steps[key]
    const offer = offerOf(key)
    if (step && !Array.isArray(step) && !stepError(step)) {
      if (key.endsWith('_check')) {
        const doc = 'doc' in step && typeof step.doc === 'string' ? step.doc.trim() : ''
        if (doc && offer) lines.push(`Offer ${offer} substitute check: ${fileName(doc)}`)
      } else if ('results' in step && Array.isArray(step.results)) {
        // A re-screen row counts only when it names the substitute package that step actually replaced.
        const names = key === 'recovery_joint_interfaces' ? chosen : new Set(offer && checkedPackage(offer) ? [checkedPackage(offer)] : [])
        const rows = step.results.filter((row): row is InterfaceResult => !!row && typeof row === 'object' && 'from_package' in row && 'to_package' in row && 'state' in row && touches(row as InterfaceResult, names))
        if (rows.length) {
          const open = rows.filter(row => row.state !== 'PASS').length
          const name = key === 'recovery_joint_interfaces' ? 'Joint interface check' : `Offer ${offer} interface check`
          const where = key === 'recovery_joint_interfaces' ? '' : ` on ${[...names][0]}`
          lines.push(`${name}: ${rows.length} screen${rows.length === 1 ? '' : 's'}${where}, ${open} not PASS`)
        }
      }
    } else if (offer && step && !Array.isArray(step) && (key.endsWith('_check') || key.endsWith('_interfaces'))) {
      const error = stepError(step)
      const kind = key.endsWith('_interfaces') ? 'interface check' : 'substitute check'
      if (typeof error === 'string' && error.trim()) lines.push(`Offer ${offer} ${kind} failed: ${error}`)
    }
    if (!offer || !key.endsWith('_check')) continue
    for (const item of run.summary.steps ?? []) {
      if (typeof item === 'string' || item.step !== key) continue
      const detail = skipDetail(item)
      if (detail) lines.push(`Offer ${offer} substitute check skipped: ${detail}`)
    }
  }
  return lines
}

/** Schedule rows for one dates item, in file order. The step is schedule.json (`{rows}`), joined by `item`. `row` is the spreadsheet row. */
export function scheduleActivities(run: RunData, item: string): ScheduleRow[] {
  const step = run.steps.schedule
  if (!step || Array.isArray(step) || !('rows' in step)) return []
  const rows = (step as ScheduleStep).rows
  if (!Array.isArray(rows)) return []
  return rows.filter(row => row?.item === item && typeof row.activity === 'string' && typeof row.need_by === 'string')
}

/** Keep server urgency; older recordings have no rank. */
export function scheduleRows(run: RunData): DateResult[] {
  return [...((run.steps.dates as DateRun | undefined)?.results ?? [])]
    .sort((a, b) => (a.rank ?? Infinity) - (b.rank ?? Infinity))
}

/** Read the stated site date, never reconstruct it with new calendar arithmetic. */
export function requiredOnSite(row: DateResult): string {
  const explicit = [...row.calc.matchAll(/required[ _-]on[ _-]site\s*[:=]?\s*(\d{4}-\d{2}-\d{2})/gi)].map(match => match[1])
  const dates = explicit.length ? explicit : [...row.calc.matchAll(/(?:earliest|latest):\s*(\d{4}-\d{2}-\d{2})\s*-/g)].map(match => match[1])
  return dates.length && new Set(dates).size === 1 ? dates[0] : 'not computed'
}

/** Only link finding ids actually named in the server's calculation or drivers. */
export function scheduleFindings(run: RunData, row: DateResult) {
  const tokens = new Set([row.calc, ...(row.drivers ?? [])].join(' ').split(/[^\w-]+/))
  return complianceRows(run).flatMap(source => source.data.findings
    .filter(finding => finding.verdict !== 'complies' && tokens.has(finding.requirement_id))
    .map(finding => ({ finding, target: findingTarget(run, finding) })))
}

/** Interface screens the server counted as open items, named as "<rule> screen <from>-><to>" in the drivers. */
export function scheduleScreens(run: RunData, row: DateResult) {
  const text = [row.calc, ...(row.drivers ?? [])].join(' ')
  return latestInterfaces(run).filter(screen => text.includes(`${screen.rule.replace(/_/g, ' ')} screen ${screen.from_package}->${screen.to_package}`))
}

/** Compare the recorded delivery options without making an award decision in the UI. */
export function deliveryOptions(run: RunData) {
  const level = levelOf(run)
  if (level?.award?.state !== 'needs_human') return []
  const bids = priceGroups(run).groups.flatMap(group => group.bids)
  const options = bids.flatMap(bid => {
    const delivery = level.delivery?.find(row => row.item === bid.bidder)
    return delivery ? [{ bid, delivery }] : []
  })
  return options.some(row => row.delivery.state === 'on_track') && options.some(row => row.delivery.state !== 'on_track') ? options : []
}

export interface TraceRow { record: TraceRecord; start: number; step: string | null; models: TraceRecord[]; depth: number }
/** Tool calls in start order, each with the model calls it made and the saved step it produced.
 *  Model calls whose tool call is missing from the trace are returned separately, never dropped. */
export function traceRows(records: TraceRecord[], steps: RunData['steps']): { rows: TraceRow[]; orphans: TraceRecord[]; origin: number } {
  const ends = (r: TraceRecord) => Date.parse(r.time)
  const tools = records.filter(r => r.kind === 'tool' && r.run_id)
  const starts = tools.map(r => ends(r) - r.seconds * 1000)
  const origin = Math.min(...starts, ...records.map(ends).filter(Number.isFinite))
  const stepOf = new Map<string, string>()
  for (const [key, step] of Object.entries(steps)) {
    const id = !Array.isArray(step) && 'run' in step ? (step.run as { log_id?: string } | undefined)?.log_id : undefined
    if (id && !stepOf.has(id)) stepOf.set(id, key)
  }
  const ids = new Set(tools.map(r => r.run_id))
  const depth = (r: TraceRecord, seen = 0): number => {
    const parent = r.parent_id ? tools.find(t => t.run_id === r.parent_id) : undefined
    return parent && seen < 5 ? 1 + depth(parent, seen + 1) : 0
  }
  const rows = tools.map((record, i) => ({
    record, start: (starts[i] - origin) / 1000, step: stepOf.get(record.run_id!) ?? null, depth: depth(record),
    models: records.filter(m => m.kind === 'model' && m.call_id === record.run_id).sort((a, b) => ends(a) - ends(b)),
  })).sort((a, b) => a.start - b.start)
  const orphans = records.filter(m => m.kind === 'model' && !(m.call_id && ids.has(m.call_id)))
  return { rows, orphans, origin }
}

/** Read optional bid and leveling steps in one place. */
export const bidsOf = (run: RunData): Bid[] => Array.isArray(run.steps.bids) ? run.steps.bids : []
export const levelOf = (run: RunData): LevelResult | undefined => run.steps.level as LevelResult | undefined
export const packageRecords = (run: RunData) => toolSteps(run.steps).flatMap(([, step]) => 'package' in step && step.package ? [step.package] : [])
export const spareDays = (row: DateResult) => `${signed(row.spare_days_min)} to ${signed(row.spare_days_max)} spare days`
export const coverageText = (coverage: ExtractResult['coverage'] | undefined | null, fallback = '\u2014') => coverage ? `${coverage.accounted} of ${coverage.units} text units accounted for` : fallback
/** Private mode (local or private-network model only) is named, so a misconfigured endpoint is obvious. */
export const modelLabel = (config: Config) => (config.offline || !config.key_set ? 'Replay \u00b7 no model'
  : `${config.model ?? 'Model unavailable'} \u00b7 key set`) + (config.private ? ' \u00b7 private' : '')
/** Deep links use the finding's stable source, not its current list position. */
export function itemTarget(runId: string, item: OpenItem, context: 'overview' | 'needs' = 'overview'): string {
  if (context === 'needs' && item.requirement) return href(runId, 'compliance', { step: item.step ?? '', pkg: item.pkg ?? '', req: item.requirement })
  if (item.requirement && item.step) return href(runId, 'compliance', { step: item.step, req: item.requirement })
  if (item.key.startsWith('interface:')) return href(runId, 'interfaces', { interface: item.key.slice(10) })
  if (item.key.startsWith('dates:')) return href(runId, 'schedule')
  if (context === 'needs' && item.tool === 'Changes') return href(runId, 'changes')
  return href(runId, 'needs', { item: item.key })
}
export const worstState = (rows: MapResult[]) => rows.find(row => row.state === 'INVESTIGATE') ?? rows.find(row => row.state === 'INDETERMINATE') ?? rows[0]
export const selectInterface = (rows: MapResult[], requested: string | null, previous: string | null) => rows.find(row => interfaceKey(row) === requested) ?? rows.find(row => interfaceKey(row) === previous) ?? rows.find(row => row.state === 'INVESTIGATE') ?? rows[0]
/** Keep adjacent words in a diff under one continuous insertion/deletion mark. */
export function mergeDiffRun(change: Change): DiffWord[] {
  const runs: DiffWord[] = []
  for (const part of wordDiff(change)) {
    const last = runs.at(-1)
    if (last?.kind === part.kind) last.text += ` ${part.text}`
    else runs.push({ ...part })
  }
  return runs
}
export const interfaceLabel = (key: string) => `${label(key.split(':')[0])} ${key.split(':')[1]?.replace('->', ' \u2192 ') ?? ''}`
export const stripPrefix = (reason: string) => reason.replace(/^model reading: \w+;\s*/, '')
/** Select/filter/fold Compliance while preserving the person's previous selection. */
export function complianceSelection(run: RunData, query: URLSearchParams, previous: { step?: string; requirement: string | null }, compliesOpen?: string) {
  const rows = complianceRows(run)
  const current = rows.find(row => row.step === query.get('step')) ?? rows.find(row => row.name === query.get('pkg')) ?? rows[0]
  const filter = verdicts.find(value => value === query.get('verdict'))
  const findings = problemsFirst(current?.data.findings.filter(finding => !filter || finding.verdict === filter) ?? [])
  const selected = findings.find(finding => finding.requirement_id === query.get('req')) ?? findings.find(finding => previous.step === current?.step && finding.requirement_id === previous.requirement) ?? findings[0]
  const complying = findings.filter(finding => finding.verdict === 'complies').length
  const foldable = !filter && complying > 0 && complying < findings.length
  const folded = foldable && compliesOpen !== current?.step && selected?.verdict !== 'complies'
  const shown = folded ? findings.filter(finding => finding.verdict !== 'complies') : findings
  return { rows, current, filter, findings, selected, complying, foldable, folded, shown }
}
/** Display recorded award reasons without making a new award decision. */
export function awardText(text: string): string {
  return text
    .replace(/\b(\d{4,}(?:\.\d+)?) ([A-Z]{3})\b/g, (_, value: string, unit: string) => `${unit} ${number(Number(value))}`)
    .replace(/(R\d+): (\w+): model reading: \2;\s*/g, '$1 $2 \u00b7 ')
    .replace(/(R\d+): (complies|deviates|missing|needs_human): /g, '$1 $2 \u00b7 ')
}
export const percent = (value: number | null) => value === null ? 'not run' : `${number(value * 100)}%`
export function scoreValue(metric: ScoreMetric): string {
  if (metric.id === 'B2') return 'see per-tool table'
  if (metric.value === null) return 'not run'
  if (typeof metric.value === 'number') return metric.target.includes('%') ? percent(metric.value) : number(metric.value)
  if (typeof metric.value === 'string') return metric.value
  return Object.entries(metric.value).map(([key, value]) => `${key} ${percent(value as number)}`).join(' \u00b7 ')
}
/** A zero list cost does not establish whether saved model calls were replayed. */
export function savedCost(row: SavedRun, detail: RunData | null | undefined, error?: string | null): string {
  let cost = 'Checking recorded answers\u2026'
  if (error) cost = 'Cost unavailable \u00b7 replay status unavailable'
  if (detail || row.cost_usd !== 0) cost = runCost(detail?.summary ?? row, detail?.steps)
  return cost
}
export const clock = (ms: number) => new Date(ms).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
export const short = (hash?: string | null) => hash ? hash.slice(0, 10) : '\u2014'
export const tokens = (records: TraceRecord[]) => records.reduce((sum, row) => [sum[0] + (row.input_tokens ?? 0), sum[1] + (row.output_tokens ?? 0)], [0, 0])
export const live = (records: TraceRecord[]) => records.filter(row => !row.cached)
export const cost = (records: TraceRecord[]) => !live(records).length ? 'replayed, no cost'
  : live(records).some(row => row.cost_known === false) ? 'unknown (price not set)' : usd(records.reduce((sum, row) => sum + row.cost_usd, 0))
