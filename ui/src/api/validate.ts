/** Owns validation of untrusted API payloads before they reach screens. */
import { verdicts, ruleIds, interfaceStates, dateStates, packageTypes, equivalentStates, equivalentVerdicts } from '../domain/types.ts'
export const object = (value: unknown): value is Record<string, unknown> => typeof value === 'object' && value !== null && !Array.isArray(value)
export const finite = (value: unknown) => typeof value === 'number' && Number.isFinite(value)
const strings = (value: unknown) => Array.isArray(value) && value.every(item => typeof item === 'string')
export const rows = (value: unknown, valid: (row: unknown) => boolean) => Array.isArray(value) && value.every(valid)
const cite = (value: unknown) => object(value) && typeof value.doc === 'string' && finite(value.page) && Number.isInteger(value.page) && Number(value.page) >= 1 && typeof value.quote === 'string' && typeof value.verified === 'boolean'
const finding = (value: unknown) => object(value) && typeof value.requirement_id === 'string' && typeof value.doc === 'string' && (verdicts as readonly string[]).includes(String(value.verdict)) && finite(value.confidence) && typeof value.reason === 'string' && typeof value.decided_by === 'string' && strings(value.needs) && (value.evidence == null || cite(value.evidence))
const input = (value: unknown) => object(value) && typeof value.package === 'string' && typeof value.name === 'string' && finite(value.value) && typeof value.unit === 'string' && cite(value.cite)
const interfaceResult = (value: unknown) => object(value) && (ruleIds as readonly string[]).includes(String(value.rule)) && typeof value.from_package === 'string' && typeof value.to_package === 'string' && (interfaceStates as readonly string[]).includes(String(value.state)) && rows(value.inputs, input) && typeof value.calc === 'string' && ['result', 'limit', 'margin_pct'].every(key => value[key] == null || finite(value[key])) && strings(value.assumptions) && strings(value.needs) && typeof value.action === 'string'
export const review = (value: unknown) => object(value) && typeof value.key === 'string' && ['accept', 'override', 'resolve', 'reopen'].includes(String(value.decision)) && typeof value.time === 'string' && Number.isFinite(Date.parse(value.time)) && typeof value.note === 'string' && typeof value.reviewer === 'string'
const packageRecord = (value: unknown) => value == null || (object(value) && typeof value.package === 'string' && typeof value.type === 'string' && typeof value.doc === 'string')
export const revision = (value: unknown) => object(value) && typeof value.old === 'string' && !!value.old.trim() && typeof value.new === 'string' && !!value.new.trim() && (value.package == null || typeof value.package === 'string')
export const summary = (value: unknown) => object(value) && (value.cost_known === undefined || typeof value.cost_known === 'boolean') && ['cost_usd', 'original_cost_usd', 'cache_hits', 'seconds'].every(key => value[key] == null || finite(value[key])) && (value.project == null || typeof value.project === 'string') && (value.revisions == null || rows(value.revisions, revision)) && (value.steps == null || rows(value.steps, row => typeof row === 'string' || (object(row) && typeof row.step === 'string' && (row.error == null || typeof row.error === 'string') && (row.reason == null || typeof row.reason === 'string') && (row.skipped == null || typeof row.skipped === 'boolean' || typeof row.skipped === 'string'))))
const pageText = (value: unknown) => value == null || (object(value) && Number.isInteger(value.page) && Number(value.page) >= 1 && typeof value.text === 'string')
const changes = (value: unknown) => rows(value, row => object(row) && ['modified', 'added', 'removed'].includes(String(row.type)) && ['layout', 'value', 'wording'].includes(String(row.class)) && typeof row.requirement === 'boolean' && pageText(row.old) && pageText(row.new) && typeof row.removed_words === 'string' && typeof row.added_words === 'string' && (row.confidence == null || fraction(row.confidence)))
export const count = (value: unknown) => finite(value) && Number.isInteger(value) && Number(value) >= 0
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
  return (value.synthetic === undefined || typeof value.synthetic === 'boolean') && strings(value.issues) && rows(value.dangerous_errors, row => object(row) && ['requirement', 'doc', 'gold', 'predicted'].every(key => typeof row[key] === 'string')) && rows(value.interfaces, row => object(row) && typeof row.id === 'string' && typeof row.correct === 'boolean' && (row.state === undefined || (interfaceStates as readonly string[]).includes(String(row.state))) && (row.result == null || finite(row.result)) && (row.reason === undefined || typeof row.reason === 'string')) && rows(value.adversarial, row => object(row) && typeof row.id === 'string' && typeof row.expect === 'string' && typeof row.correct === 'boolean') && object(value.costs) && Object.values(value.costs).every(cost) && reverify(value.reverification) && count(value.exit_code)
}
const dateString = (value: unknown) => typeof value === 'string' && Number.isFinite(Date.parse(value))
const dateResult = (row: unknown) => object(row) && typeof row.item === 'string' && dateString(row.order_by_earliest) && dateString(row.order_by_latest) && typeof row.calc === 'string' && finite(row.spare_days_min) && finite(row.spare_days_max) && (dateStates as readonly string[]).includes(String(row.state))
  && (row.approve_by == null || dateString(row.approve_by)) && (row.submit_by == null || dateString(row.submit_by))
  && (row.cycles === undefined || count(row.cycles)) && (row.drivers === undefined || strings(row.drivers))
  && (row.action === undefined || typeof row.action === 'string') && (row.rank == null || (count(row.rank) && Number(row.rank) >= 1))
const leadTime = (value: unknown) => value == null || (object(value) && finite(value.weeks_min) && finite(value.weeks_max)
  && Number(value.weeks_min) >= 0 && Number(value.weeks_max) >= Number(value.weeks_min)
  && ['approval', 'order', 'unknown'].includes(String(value.basis)) && (value.cite == null || cite(value.cite)))
export { recoveryStepKey } from '../domain/types.ts'
const recoveryCheck = (key: string) => /^recovery_sub_\d+_check$/.test(key)
const recoveryInterfaces = (key: string) => /^recovery_sub_\d+_interfaces$/.test(key) || key === 'recovery_joint_interfaces'
/** String enum member. Unlike a String() coercion, a one-element array is not a member. */
const literal = (list: readonly string[], value: unknown) => typeof value === 'string' && list.includes(value)
const packageValue = (value: unknown) => value == null || (object(value) && finite(value.value) && typeof value.unit === 'string' && cite(value.cite) && fraction(value.confidence))
const equivalentPackage = (value: unknown) => value == null || (object(value) && typeof value.package === 'string' && literal(packageTypes, value.type) && typeof value.doc === 'string' && typeof value.supplier_doc === 'boolean' && object(value.values) && Object.values(value.values).every(packageValue))
const equivalentScreen = (value: unknown) => object(value) && literal(ruleIds, value.rule) && literal(interfaceStates, value.state) && interfaceResult(value) && fraction(value.confidence)
const openRow = (value: unknown) => object(value) && (value.kind === 'finding' || value.kind === 'screen') && typeof value.ref === 'string' && typeof value.state === 'string' && typeof value.reason === 'string' && (value.confidence == null || fraction(value.confidence)) && (value.cite == null || cite(value.cite))
/** discovery.evaluate sets supported only with no error, an empty gate, no blockers, no unchecked rows, and every screen PASS with nothing needed. */
function supportedCandidate(value: unknown): boolean {
  if (!object(value)) return false
  if (value.state !== 'supported') return true
  const screens = value.screens
  if (value.error != null || value.gate !== '' || !Array.isArray(value.blockers) || value.blockers.length > 0 || value.unchecked_rows !== 0) return false
  // discovery.evaluate also leaves a supported sheet with no open or listed rows, no warnings, a package
  // record, and a confidence no higher than any of its screens (it takes the minimum).
  if (value.open_rows !== 0 || !Array.isArray(value.rows) || value.rows.length > 0 || !Array.isArray(value.warnings) || value.warnings.length > 0 || !object(value.package)) return false
  const confidence = value.confidence
  return Array.isArray(screens) && screens.length > 0 && screens.every(screen => object(screen) && screen.state === 'PASS' && Array.isArray(screen.needs) && screen.needs.length === 0 && screen.confidence === 0.9 /* CONFIDENCE.screen_pass */ && typeof confidence === 'number' && confidence <= screen.confidence)
}
/** discovery.rank: supported, needs_human, falls_short; then fewer open rows; then id. Ranks run 1..n in that order. */
const stateOrder: Record<string, number> = { supported: 0, needs_human: 1, falls_short: 2 }
function ranked(candidates: unknown[]): boolean {
  return candidates.every((candidate, index) => {
    if (!object(candidate) || candidate.rank !== index + 1) return false
    if (index === 0) return true
    const before = candidates[index - 1] as Record<string, unknown>
    const order = [stateOrder[String(before.state)], Number(before.open_rows), String(before.id)]
    const here = [stateOrder[String(candidate.state)], Number(candidate.open_rows), String(candidate.id)]
    return order[0] < here[0] || (order[0] === here[0] && (order[1] < here[1] || (order[1] === here[1] && String(order[2]) <= String(here[2]))))
  })
}
const equivalentCandidate = (value: unknown) => object(value) && typeof value.id === 'string' && typeof value.doc === 'string' && typeof value.manufacturer === 'string' && typeof value.model === 'string' && typeof value.sample === 'boolean' && literal(equivalentStates, value.state) && (value.rank == null || (finite(value.rank) && Number.isInteger(value.rank))) && count(value.open_rows) && count(value.unchecked_rows) && rows(value.rows, openRow) && typeof value.gate === 'string' && strings(value.blockers) && strings(value.warnings) && equivalentPackage(value.package) && rows(value.screens, equivalentScreen) && fraction(value.confidence) && (value.error == null || typeof value.error === 'string') && supportedCandidate(value)
/** service.py: verdict is equivalent_found iff at least one candidate is supported. */
function equivalents(value: Record<string, unknown>): boolean {
  const run = value.run
  if (typeof value.package !== 'string' || !literal(packageTypes, value.package_type) || typeof value.library !== 'string' || !literal(equivalentVerdicts, value.verdict)) return false
  if (!rows(value.candidates, equivalentCandidate) || !strings(value.skipped) || !strings(value.needs_human) || !(value.error == null || typeof value.error === 'string')) return false
  if (!object(run) || !count(run.input_tokens) || !count(run.output_tokens) || !finite(run.cost_usd) || !finite(run.seconds) || !count(run.cache_hits) || (run.cost_known !== undefined && typeof run.cost_known !== 'boolean')) return false
  // service.find_equivalents stops at discovery.MAX_CANDIDATES (12).
  if (!Array.isArray(value.candidates) || value.candidates.length > 12 || !ranked(value.candidates)) return false
  // service.find_equivalents returns no candidates with an error; load_library rejects repeated ids.
  if (value.error != null && value.candidates.length > 0) return false
  if (new Set(value.candidates.map(candidate => object(candidate) ? candidate.id : null)).size !== value.candidates.length) return false
  // A supported sheet was evaluated as the run's package: its record is that package, at least NEEDS_HUMAN_BELOW
  // (0.70) sure, and every screen it passed names that package as an end or an input (discovery.applicable).
  const target = value.package
  const applies = (screen: unknown) => object(screen) && (screen.from_package === target || screen.to_package === target
    || (Array.isArray(screen.inputs) && screen.inputs.some(input => object(input) && input.package === target)))
  if (value.candidates.some(candidate => object(candidate) && candidate.state === 'supported' && (
    !object(candidate.package) || candidate.package.type !== value.package_type || candidate.package.package !== target
    || typeof candidate.confidence !== 'number' || candidate.confidence < 0.7
    || !Array.isArray(candidate.screens) || !candidate.screens.every(applies)))) return false
  const supported = value.candidates.some(candidate => object(candidate) && candidate.state === 'supported')
  return (value.verdict === 'equivalent_found') === supported
}
export function validStep(key: string, value: unknown): boolean {
  if (key === 'bids') return rows(value, row => object(row) && typeof row.bidder === 'string' && typeof row.doc === 'string' && leadTime(row.lead_time) && rows(row.qualifications, cite) && (row.price == null || (object(row.price) && finite(row.price.value) && typeof row.price.unit === 'string' && cite(row.price.cite))))
  if (!object(value)) return false
  if (key === 'reverify') return reverify(value)
  if (key === 'scorecard') return scorecard(value)
  if (typeof value.error === 'string' && value.error.trim()) return true
  if (!object(value.run) || typeof value.run.tool !== 'string' || (value.run.cost_known !== undefined && typeof value.run.cost_known !== 'boolean')) return false
  if (key === 'extract') return rows(value.requirements, row => cite(row) && object(row) && typeof row.id === 'string' && typeof row.parameter === 'string' && (row.confidence == null || fraction(row.confidence))) && object(value.coverage) && finite(value.coverage.units) && finite(value.coverage.accounted) && strings(value.needs_human) && typeof value.doc === 'string'
  if (key.startsWith('package_') || key.startsWith('submittal_') || recoveryCheck(key)) return typeof value.doc === 'string' && rows(value.findings, finding) && strings(value.needs_human) && packageRecord(value.package)
  if (key.startsWith('changes')) return (value.study_update_request == null || typeof value.study_update_request === 'string') && typeof value.same_document === 'boolean' && typeof value.addendum_like === 'boolean' && changes(value.changes) && rows(value.repointed, row => object(row) && typeof row.id === 'string' && Number.isInteger(row.old_page) && (row.new_page === null || Number.isInteger(row.new_page)) && ['unchanged', 'moved', 'stale', 'removed'].includes(String(row.status))) && rows(value.rerun, interfaceResult) && strings(value.untouched) && strings(value.needs_human)
  if (key === 'interfaces' || key === 'interfaces_current' || recoveryInterfaces(key)) return rows(value.results, interfaceResult) && (value.study_update_request == null || typeof value.study_update_request === 'string')
  if (key === 'dates') return rows(value.results, dateResult)
  if (key === 'level') return (value.delivery === undefined || rows(value.delivery, dateResult)) && rows(value.rows, row => object(row) && typeof row.requirement_id === 'string' && typeof row.shared_gap === 'boolean' && rows(row.cells, cell => object(cell) && typeof cell.bidder === 'string' && finding(cell.finding))) && (value.award == null || (object(value.award) && ['recommend', 'needs_human'].includes(String(value.award.state)) && finite(value.award.confidence) && (value.award.bidder == null || typeof value.award.bidder === 'string') && strings(value.award.reasons) && strings(value.award.open_items) && (value.award.questions == null || strings(value.award.questions))))
  if (key === 'equivalents') return equivalents(value)
  return false
}
