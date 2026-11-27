import type { Bid, Change, ChangeResult, Cite, DateResult, DateRun, ExtractResult, Finding, InterfaceResult, InterfaceRun, LevelResult, Review, RunData, Step, SubmittalResult, Summary, ToolStep, Verdict, TraceRecord } from './types.ts'

export const verdicts: Verdict[] = ['complies', 'deviates', 'missing', 'needs_human']
const problemOrder: Record<Verdict, number> = { deviates: 0, missing: 1, needs_human: 2, complies: 3 }
/** Problems first (deviates, missing, needs a person), then complies; requirement order kept within each.
 * One deviation is not buried under a long run of compliant rows. */
export function problemsFirst<T extends { verdict: Verdict }>(findings: T[]): T[] {
  return [...findings].sort((a, b) => problemOrder[a.verdict] - problemOrder[b.verdict])
}
export const labels: Record<Verdict, string> = { complies: 'Complies', deviates: 'Deviates', missing: 'Missing', needs_human: 'Needs a person' }
export const ruleNames = { fault_duty: 'Fault duty', voltage_match: 'Voltage match', secondary_protection: 'Secondary protection', ups_bypass: 'UPS bypass', chiller_feeder: 'Chiller feeder', generator_ats: 'Generator to transfer switch', ground_fault: 'Ground-fault protection' }
/** One vocabulary for parameters and rule names across the review workspace. */
export function label(parameter: string, packageType?: string): string {
  const names: Record<string, string> = { ...ruleNames, ats: 'transfer switch', ampere_a: 'Continuous rating', wcr_ka: 'Withstand and closing rating', gfp: 'Ground-fault protection', secondary_ln_v: 'Secondary line-to-neutral voltage', subtransient_x_pct: 'Subtransient reactance', sccr_ka: 'Short-circuit rating', kva: 'Capacity', kva_rating: 'Capacity', impedance_pct: 'Impedance', impedance_min_pct: 'Guaranteed minimum impedance', secondary_v: 'Secondary voltage', primary_v: 'Primary voltage', voltage_v: 'Voltage', main_breaker_a: 'Main breaker', phases: 'Phases', wires: 'Wires', hz: 'Frequency', mca_a: 'Minimum circuit ampacity', mocp_a: 'Maximum overcurrent protection', ampacity_a: 'Conductor ampacity', ocpd_a: 'Feeder breaker', fault_mva: 'Utility fault level', voltage_tol_pct: 'Voltage tolerance' }
  // Package type is reserved for names whose meaning depends on the equipment.
  void packageType
  if (names[parameter]) return names[parameter]
  const units: Record<string, string> = { pct: '%', kva: 'kVA', kv: 'kV', ka: 'kA', hz: 'Hz', v: 'V', a: 'A', db: 'dB', mva: 'MVA', c: '°C' }
  return parameter.split('_').map((word, index) => units[word] ?? (index === 0 ? word.charAt(0).toUpperCase() + word.slice(1) : word)).join(' ')
}
export function fileName(path: string): string {
  const name = path.split(/[\\/]/).pop() || 'Unknown document'
  return name.includes('.') || name === 'Unknown document' ? name : `${name}.pdf`
}
export const words = (value: string) => value.replaceAll('_', ' ')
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
/** Proof files describe the run; they are not additional tool calls or diagnostics. */
export function toolSteps(steps: RunData['steps']): [string, ToolStep][] {
  return Object.entries(steps).filter(([key]) => isTool(key)) as [string, ToolStep][]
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
  const bidDocs = new Set([...(Array.isArray(run.steps.bids) ? run.steps.bids.map(bid => bid.doc) : []), ...((run.steps.level as LevelResult | undefined)?.rows ?? []).flatMap(row => row.cells.map(cell => cell.finding.doc))])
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
export function latestInterfaces(run: RunData, throughRevision?: string): MapResult[] {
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
export interface OpenItem { key: string; title: string; text: string; where: string; tool: string; reason: string; needs: string[]; priority: number; cite?: Cite; step?: string; requirement?: string; pkg?: string; review?: Review }
/** Decisions only, ordered by consequence; diagnostic notes belong on Runs. */
export function reviewItems(run: RunData): OpenItem[] {
  const items = new Map<string, OpenItem>()
  const add = (item: OpenItem) => items.set(item.key, item)
  const need = (key: string, title: string, text: string, where: string, tool: string, priority: number, extra: Partial<OpenItem> = {}) => add({ key, title, text, reason: text, needs: [text], where, tool, priority, ...extra })
  const extract = run.steps.extract as ExtractResult | undefined
  const findingItem = (row: Finding, key: string, tool: string, step?: string, pkg?: string) => {
    if (!['deviates', 'needs_human'].includes(row.verdict)) return
    const requirement = extract?.requirements?.find(item => item.id === row.requirement_id)
    const bidder = (Array.isArray(run.steps.bids) ? run.steps.bids : []).find(bid => bid.doc === row.doc)?.bidder ?? (run.steps.level as LevelResult | undefined)?.rows.flatMap(item => item.cells).find(cell => sameFinding(cell.finding, row))?.bidder
    const subject = bidder ? `Bid ${bidder}` : pkg ?? fileName(row.doc)
    const value = row.evidence?.verified && row.evidence.value != null ? `${row.evidence.value}${row.evidence.unit ? ` ${row.evidence.unit}` : ''}` : ''
    // "sound level dB 66 dB" reads twice: drop a trailing unit word when the value prints that unit.
    const named = requirement ? label(requirement.parameter) : 'Supplier response'
    const unit = value ? row.evidence?.unit : undefined
    const parameter = unit && named.endsWith(` ${unit}`) ? named.slice(0, -unit.length - 1) : named
    const operators = { '=': '=', '>=': '≥', '<=': '≤', range: '', standard: '', text: '' }
    const required = requirement?.verified && requirement.value != null ? `, required ${operators[requirement.operator]} ${requirement.value}${requirement.operator === 'range' ? `–${requirement.value_max ?? '?'}` : ''}${requirement.unit ? ` ${requirement.unit}` : ''}` : ''
    const title = `${subject}: ${parameter.charAt(0).toLowerCase() + parameter.slice(1)}${value ? ` ${value}${required}` : ` · ${labels[row.verdict]}`}`
    need(key, title, title, `${fileName(row.doc)} · ${row.requirement_id}`, tool, row.verdict === 'deviates' ? 1 : 3, { reason: row.reason, cite: row.evidence ?? undefined, needs: row.needs.length ? row.needs : ['Confirm the supplier response against the requirement.'], step, pkg, requirement: row.requirement_id })
  }
  for (const { step, data } of submittals(run)) for (const row of data.findings) {
    findingItem(row, findingKey(step, row.requirement_id), 'Compliance', step, data.package?.package)
  }
  for (const row of latestInterfaces(run)) if (row.state !== 'PASS') {
    const title = `${label(row.rule)} ${row.from_package} → ${row.to_package}: ${row.rule === 'ground_fault' ? (row.state === 'INVESTIGATE' ? 'protection not provided on a main that needs it' : 'confirm protection on the main') : row.result == null || row.limit == null ? 'confirm screening inputs' : `${number(row.result)}${['fault_duty', 'generator_ats'].includes(row.rule) ? ' kA' : ''} against a ${number(row.limit)}${['fault_duty', 'generator_ats'].includes(row.rule) ? ' kA rating' : ' limit'}`}`
    need(`interface:${interfaceKey(row)}`, title, title, `${row.from_package} → ${row.to_package}`, 'Interfaces', row.state === 'INVESTIGATE' ? 0 : 4, { reason: row.action || row.needs.join('; ') || 'Confirm the screening inputs.', cite: row.inputs.find(input => input.cite.verified)?.cite, needs: row.needs.length ? row.needs : [row.action || 'Ask the engineer to review this connection and its calculation.'] })
  }
  for (const [step, data] of changeSteps(run)) {
    if (data.error) continue
    const source = revisionSource(run, step)
    const where = source ? `${fileName(source.old)} → ${fileName(source.new)}` : 'Document revision'
    if (data.addendum_like || !data.same_document) need(`${step}:handoff`, data.addendum_like ? 'Confirm addendum instructions' : 'Confirm the revision documents', data.needs_human?.join('; ') || 'Confirm these documents before applying the revision.', where, 'Changes', 5, { step })
    for (const row of data.repointed ?? []) if (row.status === 'stale') {
      const requirement = extract?.requirements.find(item => item.id === row.id)
      const title = `Recheck ${requirement ? label(requirement.parameter).toLowerCase() : 'changed requirement'} after revision`
      need(`${step}:stale:${row.id}`, title, 'The previously cited text changed; review the current document.', where, 'Changes', 5, { step })
    }
  }
  const level = run.steps.level as LevelResult | undefined
  if (level?.award?.state === 'needs_human') for (const text of level.award.open_items) need(`award:${encodeURIComponent(text)}`, `Award: ${text}`, text, 'Award', 'Bids', 6)
  for (const row of level?.rows ?? []) for (const cell of row.cells) {
    const finding = cell.finding
    const submitted = submittals(run).find(({ data }) => data.findings.some(item => sameFinding(item, finding)))
    if (!submitted) findingItem(finding, `level:${cell.bidder}:${finding.requirement_id}`, 'Bids', `level:${cell.bidder}`)
  }
  for (const row of scheduleRows(run)) if (row.state !== 'on_track') need(`dates:${row.item}`, `${row.item}: ${row.action || 'not computed'}`, row.action || 'not computed', row.item, 'Dates', 2)
  return [...items.values()].sort((a, b) => a.priority - b.priority).map(item => ({ ...item, review: latestReview(run.reviews, item.key) }))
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
  const award = (run.steps.level as LevelResult | undefined)?.award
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
  // ponytail: one million LCS cells, use linear-space diff if long clauses need finer marks.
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
  const cell = (run.steps.level as LevelResult | undefined)?.rows.flatMap(row => row.cells).find(cell => sameFinding(cell.finding, finding))
  return submitted ? { step: submitted.step, pkg: submitted.data.package?.package ?? '', req: finding.requirement_id } : { step: `level:${cell?.bidder ?? ''}`, req: finding.requirement_id }
}
/** A level-only saved run still has findings that Compliance can inspect. */
export function complianceRows(run: RunData) {
  const submitted = documentRows(run)
  const rows = [...submitted]
  const level = run.steps.level as LevelResult | undefined
  for (const bidder of bidMatrix(run).bidders) {
    const findings = (level?.rows ?? []).flatMap(row => row.cells.filter(cell => cell.bidder === bidder).map(cell => cell.finding))
    if (!findings.length || findings.every(finding => submitted.some(row => row.data.findings.some(saved => sameFinding(saved, finding))))) continue
    const data: SubmittalResult = { doc: findings[0].doc, package: null, findings, counts: verdictCounts(findings), needs_human: [], run: level!.run, error: null }
    rows.push({ step: `level:${bidder}`, data, name: `Bidder ${bidder}`, type: 'other', doc: data.doc, requirements: findings.length, counts: data.counts as Record<Verdict, number> })
  }
  return rows
}
export function bidMatrix(run: RunData) {
  const level = run.steps.level as LevelResult | undefined
  const bids = Array.isArray(run.steps.bids) ? run.steps.bids : []
  const bidders = [...new Set([...bids.map(row => row.bidder), ...(level?.rows ?? []).flatMap(row => row.cells.map(cell => cell.bidder))])]
  const docs = new Set([...bids.map(bid => bid.doc), ...(level?.rows ?? []).flatMap(row => row.cells.map(cell => cell.finding.doc))])
  const packageNames = [...new Set(submittals(run).flatMap(({ data }) => docs.has(data.doc) && data.package ? [data.package.package] : []))]
  const requirements = (run.steps.extract as ExtractResult | undefined)?.requirements ?? []
  return { bidders, packageNames, rows: (level?.rows ?? []).map(row => ({ ...row, requirement: requirements.find(req => req.id === row.requirement_id), difference: row.shared_gap || bidders.some(bidder => row.cells.find(cell => cell.bidder === bidder)?.finding.verdict !== 'complies') })) }
}
/** Different printed units get separate scales; unverified prices never enter a chart. */
export function priceGroups(run: RunData) {
  const bids = Array.isArray(run.steps.bids) ? run.steps.bids : []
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
  const bids = Array.isArray(run.steps.bids) ? run.steps.bids : []
  const level = run.steps.level as LevelResult | undefined
  const cites = [...bids.flatMap(bid => [bid.price?.cite, ...bid.qualifications]), ...(level?.rows ?? []).flatMap(row => row.cells.map(cell => cell.finding.evidence)), ...submittals(run).flatMap(row => row.data.findings.map(finding => finding.evidence))].filter((cite): cite is Cite => !!cite && cite.verified)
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
  for (const [key, step] of toolSteps(run.steps)) {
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
export function summaryIssues(summary: Summary) {
  return (summary.steps ?? []).filter(item => isTool(typeof item === 'string' ? item : item.step)).map(item => typeof item === 'string' ? { step: item, reason: item } : { step: item.step, reason: item.error || item.reason || (typeof item.skipped === 'string' ? item.skipped : item.skipped ? 'Step was skipped; no reason supplied.' : 'Step needs review.') })
}
export function runIssues(run: RunData) {
  const rows = new Map(summaryIssues(run.summary).map(row => [row.step, row]))
  for (const [key, step] of toolSteps(run.steps)) if (stepError(step) && !rows.has(key)) rows.set(key, { step: key, reason: stepError(step)! })
  return [...rows.values()]
}
export function errorCount(summary: Summary, steps: RunData['steps'] = {}) {
  const keys = new Set((summary.steps ?? []).filter(row => typeof row !== 'string' && isTool(row.step) && !!row.error).map(row => typeof row === 'string' ? row : row.step))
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
  const modelRuns = toolSteps(steps).flatMap(([, step]) => !Array.isArray(step) && step.run?.model ? [step.run] : [])
  return modelRuns.length ? modelRuns.every(info => info.cost_usd === 0) && modelRuns.some(info => info.cache_hits > 0) : summary.cost_usd === 0 && (summary.cache_hits ?? 0) > 0
}
export function runCost(summary: Summary & { cost_known?: boolean }, steps: RunData['steps'] = {}): string {
  if (summary.cost_known === false || toolSteps(steps).some(([, step]) => !Array.isArray(step) && step.run?.cost_known === false)) return 'unknown (price not set)'
  const original = summary.original_cost_usd == null ? '' : ` · Recording: ${usd(summary.original_cost_usd)}`
  return replayed(summary, steps) ? `Replayed from recorded answers${original}` : usd(summary.cost_usd)
}
export function demoName(now = new Date()) {
  const pad = (value: number) => String(value).padStart(2, '0')
  return `demo-${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}`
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
  const level = run.steps.level as LevelResult | undefined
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
