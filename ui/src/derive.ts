import type { ChangeResult, DateRun, Finding, InterfaceResult, InterfaceRun, LevelResult, Review, RunData, Step, SubmittalResult, Verdict } from './types.ts'

export const verdicts: Verdict[] = ['complies', 'deviates', 'missing', 'needs_human']
export const labels: Record<Verdict, string> = { complies: 'Complies', deviates: 'Deviates', missing: 'Missing', needs_human: 'Needs a person' }
export const ruleNames = { fault_duty: 'Fault duty', voltage_match: 'Voltage match', secondary_protection: 'Secondary protection', ups_bypass: 'UPS bypass', chiller_feeder: 'Chiller feeder' }
export function fileName(path: string): string {
  const name = path.split(/[\\/]/).pop() || 'Unknown document'
  return name.includes('.') || name === 'Unknown document' ? name : `${name}.pdf`
}
export const words = (value: string) => value.replaceAll('_', ' ')
export const number = (value: number | null | undefined) => value == null || !Number.isFinite(value) ? '—' : new Intl.NumberFormat('en', { maximumFractionDigits: 2 }).format(value)
export const signed = (value: number | null | undefined) => value == null ? '—' : `${value < 0 ? '−' : '+'}${number(Math.abs(value))}`
export const interfaceKey = (row: InterfaceResult) => `${row.rule}:${row.from_package}->${row.to_package}`
export const stepError = (step: Step | undefined) => step && !Array.isArray(step) ? step.error : null
export const findingKey = (step: string, id: string) => `finding:${step}:${id}`
export const latestReview = (reviews: Review[], key: string) => reviews.filter(review => review.key === key).sort((a, b) => Date.parse(a.time) - Date.parse(b.time)).at(-1)

/** Count actual findings; summary totals are never a second source of truth. */
export function verdictCounts(rows: Finding[]): Record<Verdict, number> {
  const counts = { complies: 0, deviates: 0, missing: 0, needs_human: 0 }
  for (const row of rows) counts[row.verdict]++
  return counts
}
export function submittals(run: RunData) {
  return Object.entries(run.steps).filter(([key]) => key.startsWith('submittal_')).map(([step, value]) => ({ step, data: value as SubmittalResult }))
}
export function packages(run: RunData) {
  return submittals(run).map(({ step, data }) => ({ step, data, name: data.package?.package ?? 'Unassigned', type: data.package?.type ?? 'other', doc: data.doc, requirements: data.findings.length, counts: verdictCounts(data.findings) }))
}
function changeSteps(run: RunData): [string, ChangeResult][] {
  // The aggregate repeats the individual changes; consume it only as a fallback.
  const entries = Object.entries(run.steps).filter(([key]) => /^changes_\d+$/.test(key)).sort(([a], [b]) => Number(a.slice(8)) - Number(b.slice(8)))
  return (entries.length ? entries : Object.entries(run.steps).filter(([key]) => key === 'changes')) as [string, ChangeResult][]
}
export type MapResult = InterfaceResult & { revision: string; rerun: boolean }
/** Replace by rule and direction, preserving unaffected results and their order. */
export function latestInterfaces(run: RunData): MapResult[] {
  const initial = (run.steps.interfaces as InterfaceRun | undefined)?.results ?? []
  const rows = new Map(initial.map(row => [interfaceKey(row), { ...row, revision: '', rerun: false }]))
  for (const [, change] of changeSteps(run)) {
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
  return [...rows.values()].map(row => row.inputs.some(input => !input.cite.verified) ? { ...row, state: 'INDETERMINATE', result: null, limit: null, margin_pct: null, calc: '', action: 'Confirm unverified inputs before using this screening.', needs: [...row.needs, 'One or more input quotes have not been verified.'] } : row)
}
export interface OpenItem { key: string; text: string; where: string; tool: string; step?: string; requirement?: string }
/** Include tool-level needs, screening handoffs and errors, without aggregate duplicates. */
export function openItems(run: RunData): OpenItem[] {
  const items = new Map<string, OpenItem>()
  const add = (item: OpenItem) => items.set(item.key, item)
  const individualChanges = changeSteps(run).map(([key]) => key)
  for (const [step, data] of Object.entries(run.steps)) {
    if (Array.isArray(data)) continue
    if (step.startsWith('changes') && !individualChanges.includes(step)) continue
    if (data.error) add({ key: `${step}:error`, text: data.error, where: step, tool: data.run?.tool ?? step })
    if ('needs_human' in data) for (const text of data.needs_human) add({ key: `${step}:need:${encodeURIComponent(text)}`, text, where: 'doc' in data ? fileName(data.doc) : step, tool: data.run?.tool ?? step, step })
    if (step.startsWith('submittal_') && 'findings' in data) for (const row of data.findings) {
      if (row.verdict === 'needs_human' || (row.evidence && !row.evidence.verified)) add({ key: findingKey(step, row.requirement_id), text: row.needs.join('; ') || row.reason, where: `${fileName(row.doc)} · ${row.requirement_id}`, tool: data.run?.tool ?? 'check_submittal', step, requirement: row.requirement_id })
    }
  }
  for (const row of latestInterfaces(run)) if (row.state !== 'PASS') add({ key: `interface:${interfaceKey(row)}`, text: row.needs.join('; ') || row.action || `${ruleNames[row.rule]} needs an engineer's review.`, where: `${row.from_package} → ${row.to_package}`, tool: 'check_interfaces' })
  const level = run.steps.level as LevelResult | undefined
  if (level?.award?.state === 'needs_human') for (const text of [...level.award.open_items, ...level.award.reasons].length ? [...level.award.open_items, ...level.award.reasons] : ['A person must review the award.']) add({ key: `award:${encodeURIComponent(text)}`, text, where: 'Award', tool: 'level_bids' })
  for (const row of level?.rows ?? []) for (const cell of row.cells) {
    const finding = cell.finding
    if (finding.verdict !== 'needs_human') continue
    const submitted = submittals(run).find(({ data }) => data.findings.some(item => item.doc === finding.doc && item.requirement_id === finding.requirement_id && item.verdict === 'needs_human'))
    if (!submitted) add({ key: `level:${cell.bidder}:${finding.requirement_id}`, text: finding.needs.join('; ') || finding.reason, where: `${cell.bidder} · ${finding.requirement_id}`, tool: 'level_bids' })
  }
  for (const row of level?.rows ?? []) if (row.shared_gap) add({ key: `level:shared:${row.requirement_id}`, text: 'No bid complies; confirm this shared gap.', where: row.requirement_id, tool: 'level_bids' })
  for (const row of (run.steps.dates as DateRun | undefined)?.results ?? []) if (row.state !== 'on_track') add({ key: `dates:${row.item}`, text: `${signed(row.spare_days_min)} to ${signed(row.spare_days_max)} spare days; review the order date.`, where: row.item, tool: 'date_consequence' })
  return [...items.values()].filter(item => !['accept', 'override', 'resolve'].includes(latestReview(run.reviews, item.key)?.decision ?? ''))
}
export function projectFinding(run: RunData): string {
  if (!Object.keys(run.steps).length) return 'No review results in this run.'
  const interfaces = latestInterfaces(run)
  const investigate = interfaces.filter(row => row.state === 'INVESTIGATE')
  const deviations = packages(run).reduce((sum, row) => sum + row.counts.deviates, 0)
  const award = (run.steps.level as LevelResult | undefined)?.award
  return [investigate.length ? `${investigate.length} interface${investigate.length === 1 ? ' needs' : 's need'} a ${investigate.every(row => row.rule === 'fault_duty') ? 'fault-study update' : 'review'}` : !interfaces.length ? 'No interface results available' : interfaces.some(row => row.state === 'INDETERMINATE') ? 'Interface screening needs a person' : 'No interfaces awaiting investigation', `${deviations} deviation${deviations === 1 ? '' : 's'}`, award?.state === 'recommend' && award.bidder ? `award recommended: ${award.bidder}` : 'award awaiting review'].join(' · ')
}
export function studyRequest(run: RunData): string {
  const current = latestInterfaces(run)
  const rows = current.filter(row => row.state === 'INVESTIGATE')
  if (!rows.length) return ''
  const original = run.steps.interfaces as InterfaceRun | undefined
  if (original?.study_update_request && current.every(row => !row.rerun && row.inputs.every(input => input.cite.verified))) return original.study_update_request
  return ['Study-update request', ...rows.map(row => [ `${ruleNames[row.rule]}: ${row.from_package} → ${row.to_package}`, row.action, row.calc, ...row.inputs.filter(input => input.cite.verified).map(input => `${input.package} · ${words(input.name)}: ${input.value} ${input.unit} — ${fileName(input.cite.doc)}, page ${input.cite.page}: "${input.cite.quote}"`), ...row.assumptions].filter(Boolean).join('\n'))].join('\n\n')
}
