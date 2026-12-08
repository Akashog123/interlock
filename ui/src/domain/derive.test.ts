import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileName, interfaceKey, latestInterfaces, latestReview, packages, openItems, projectFinding, studyRequest, verdictCounts, signed, wordDiff, reviewItems, revisions, bidMatrix, priceGroups, toolUsage, runIssues, reasonParts, updatedWords, demoName, errorCount, complianceRows, findingTarget, findingKey, label, runNotes, replayed, runCost, projectName, submittals } from './derive.ts'
import type { RunData, InterfaceResult, InterfaceRun, ChangeResult, LevelResult } from './types.ts'
import { href, parseRoute } from '../state/router.ts'
import { changeClassLabel, problemsFirst } from './derive.ts'
{
  const rows = [{ id: 1, verdict: 'complies' }, { id: 2, verdict: 'needs_human' }, { id: 3, verdict: 'deviates' },
    { id: 4, verdict: 'complies' }, { id: 5, verdict: 'missing' }, { id: 6, verdict: 'deviates' }] as const
  assert.deepEqual(problemsFirst([...rows]).map(row => row.id), [3, 6, 5, 2, 1, 4])
  assert.equal(rows[0].id, 1, 'input order is not changed')
}
import { scheduleRows, requiredOnSite, scheduleFindings, scheduleScreens, deliveryOptions } from './derive.ts'
import type { DateRun, DateResult } from './types.ts'

for (const [kind, name] of [['layout', 'Layout'], ['value', 'Value'], ['wording', 'Wording']] as const) {
  assert.equal(changeClassLabel({ class: kind, requirement: false }), name)
  assert.equal(changeClassLabel({ class: kind, requirement: true }), `${name} · requirement`)
}
console.log('Change class labels passed: all three classes, with and without the requirement flag.')

const folder = resolve(process.env.UI_REFERENCE ?? 'fixtures/demo_run')
const files = readdirSync(folder).filter(name => name.endsWith('.json'))
// open_items.json and owners.json are shared references, not run steps.
const steps = Object.fromEntries(files.filter(name => name !== 'summary.json' && name !== 'open_items.json' && name !== 'owners.json').map(name =>
  [name.slice(0, -5), JSON.parse(readFileSync(resolve(folder, name), 'utf8'))]))
const run: RunData = { id: 'reference', summary: JSON.parse(readFileSync(resolve(folder, 'summary.json'), 'utf8')), steps, reviews: [] }
const rows = packages(run)
assert.ok(rows.length > 0)
for (const row of rows) assert.deepEqual(row.counts, steps[row.step].counts, row.step)
// The demo's fault screen after the substitution, as this recording computed it (model answers vary run to run).
const revisedFault = (steps.changes_1 as ChangeResult).rerun.find(r => r.rule === 'fault_duty')!.result
const interfaces = latestInterfaces(run)
assert.equal(interfaces.length, 4)
assert.equal(interfaces.find(r => r.rule === 'ground_fault')?.state, 'INDETERMINATE', 'protection not stated on a 4000 A 480Y/277 V main')
assert.equal(interfaces.find(r => r.rule === 'fault_duty')?.result, revisedFault)
assert.equal(interfaces.find(r => r.rule === 'fault_duty')?.state, 'INVESTIGATE')
assert.match(interfaces.find(r => r.rule === 'fault_duty')?.revision ?? '', /rev1_substitution.pdf/)
assert.equal(interfaces.find(r => r.rule === 'voltage_match')?.revision, 'unchanged after revision')
const sourceKeys = new Set([...(steps.interfaces.results as InterfaceResult[]), ...(steps.changes.rerun as InterfaceResult[])].map(interfaceKey))
for (const row of interfaces) assert.ok(sourceKeys.has(interfaceKey(row)))
const items = openItems(run)
assert.equal(new Set(items.map(item => item.key)).size, items.length)
const parts = Map.groupBy(items, item => item.tool)
assert.equal(items.length, [...parts.values()].reduce((sum, part) => sum + part.length, 0))
assert.ok(items.some(item => item.title.toLowerCase().includes('winding material')))
assert.deepEqual(new Set(interfaces.map(interfaceKey)), sourceKeys)
assert.equal(items.length, 10, 'The revised demo has ten open decisions')
assert.ok(projectFinding(run).includes('1 interface needs a fault-study update'))
assert.ok(projectFinding(run).includes('award awaiting review'))
assert.equal(steps.level.award.state, 'needs_human')
assert.equal(steps.level.award.bidder, null)
assert.match(steps.level.award.reasons.join('; '), /not recommended yet: 2 spec item/)
assert.equal(steps.level.award.open_items.length, 2)
assert.match(steps.level.award.open_items[0], /changed R012/)
assert.match(steps.level.award.open_items[1], /added requirement.*permanent oil sampling port/)
assert.equal(interfaces.find(row => row.rule === 'fault_duty')?.action,
  'Confirm whether the fault study used these values; if not, request a study update.')
assert.equal(fileName('C:\\private\\ours_spec.pdf'), 'ours_spec.pdf')
assert.equal(fileName('/private/ours_spec.pdf'), 'ours_spec.pdf')
assert.equal(fileName('ours_spec'), 'ours_spec.pdf')
assert.equal(signed(0), '+0')
assert.equal(signed(null), '—')
assert.equal(parseRoute('#/unknown'), null)
assert.equal(parseRoute('#/runs/test/unknown'), null)
assert.equal(parseRoute('#/runs/%ZZ/overview'), null)
assert.equal(parseRoute(href('run with space', 'compliance', { req: 'R011', pkg: 'package&one' }))?.query.get('pkg'), 'package&one')
assert.deepEqual(verdictCounts([]), { complies: 0, deviates: 0, missing: 0, needs_human: 0 })
const empty: RunData = { id: 'empty', summary: {}, steps: {}, reviews: [] }
assert.deepEqual(packages(empty), [])
assert.deepEqual(latestInterfaces(empty), [])
assert.deepEqual(openItems(empty), [])
assert.match(projectFinding(empty), /No review results/)
const reviewed = { ...run, reviews: [{ key: items[0].key, decision: 'resolve' as const, note: '', reviewer: 'Engineer', time: '2026-11-18' }] }
assert.equal(openItems(reviewed).length, items.length - 1)
reviewed.reviews.push({ ...reviewed.reviews[0], decision: 'reopen' as 'resolve', time: '2026-11-19' })
assert.equal(openItems(reviewed).length, items.length)
console.log(`Reference checks passed: ${rows.length} submittals, ${interfaces.length} interfaces, ${items.length} open items.`)

const revised = structuredClone(run)
const aggregate = revised.steps.changes as ChangeResult
revised.steps.changes_0 = { ...aggregate, study_update_request: 'OURS server draft for first revision' }
revised.steps.changes_1 = { ...aggregate, rerun: [], untouched: [interfaceKey(aggregate.rerun[0])], study_update_request: 'OURS server draft for latest revision' }
Object.assign(revised.steps.interfaces, { study_update_request: 'Superseded request: 57.7 kA' })
assert.equal(studyRequest(revised), 'OURS server draft for latest revision')
assert.equal(studyRequest(revised, 'changes_0'), 'OURS server draft for first revision')
assert.equal(studyRequest(empty), '')
;(revised.steps.changes_1 as ChangeResult).study_update_request = null
assert.equal(studyRequest(revised), '')
delete (revised.steps.changes_1 as ChangeResult).study_update_request
assert.equal(studyRequest(revised), '')
Object.assign(revised.steps.interfaces, { study_update_request: undefined })
assert.equal(studyRequest(revised), '')
const initialDraft = structuredClone(revised)
for (const key of ['changes', 'changes_0', 'changes_1']) delete initialDraft.steps[key]
Object.assign(initialDraft.steps.interfaces, { study_update_request: 'OURS original server draft',
  results: (initialDraft.steps.interfaces as import('./types.ts').InterfaceRun).results.map(row => ({ ...row, state: 'INVESTIGATE' })) })
assert.equal(studyRequest(initialDraft), 'OURS original server draft')
// The chain below is how runs saved before interfaces_current.json read; each case mutates changes_N.
const chainOnly = (source: RunData): RunData => { const copy = structuredClone(source); delete copy.steps.interfaces_current; return copy }
const cleared = chainOnly(run)
Object.assign(cleared.steps.interfaces, { results: (cleared.steps.interfaces as { results: InterfaceResult[] }).results.map(row => ({ ...row, state: 'INVESTIGATE' })), study_update_request: 'Superseded request includes a cleared interface.' })
;(cleared.steps.changes_1 as ChangeResult).rerun[0].state = 'PASS'
assert.doesNotMatch(studyRequest(cleared), /Superseded/)
const unverified = chainOnly(run)
;(unverified.steps.changes_1 as ChangeResult).rerun[0].inputs[0].cite.verified = false
const screened = latestInterfaces(unverified).find(row => row.rule === 'fault_duty')!
assert.equal(screened.state, 'INDETERMINATE')
assert.equal(screened.result, null)
assert.equal(screened.calc, '')
assert.equal(studyRequest(unverified), '')
const zero = chainOnly(run)
;(zero.steps.changes_1 as ChangeResult).rerun[0].result = 0
;(zero.steps.changes_1 as ChangeResult).rerun[0].margin_pct = 0
assert.equal(latestInterfaces(zero).find(row => row.rule === 'fault_duty')?.result, 0)
assert.equal(signed(latestInterfaces(zero).find(row => row.rule === 'fault_duty')?.margin_pct), '+0')
assert.equal(latestReview([
  { key: 'test', decision: 'override', time: '2026-11-19', note: '', reviewer: '' },
  { key: 'test', decision: 'accept', time: '2026-11-18', note: '', reviewer: '' },
], 'test')?.decision, 'override')
// After a package revision the latest view uses the screens taken again on the current packages,
// so a screen the revision left untouched cites the current submittal, and keeps its "unchanged" label.
{
  const latest = latestInterfaces(run)
  const ground = latest.find(row => row.rule === 'ground_fault')!
  assert.ok(ground.inputs.every(input => !fileName(input.cite.doc).endsWith('rev0.pdf')), 'no citation of the replaced submittal')
  assert.match(ground.revision, /unchanged after revision/)
  assert.equal(latest.find(row => row.rule === 'fault_duty')!.rerun, true)
  assert.equal(latestInterfaces(chainOnly(run)).find(row => row.rule === 'ground_fault')!.inputs
    .some(input => fileName(input.cite.doc).endsWith('rev0.pdf')), true, 'older runs still read the chain')
  const unverifiedCurrent = structuredClone(run)
  ;(unverifiedCurrent.steps.interfaces_current as InterfaceRun).results.find(row => row.rule === 'fault_duty')!.inputs[0].cite.verified = false
  assert.equal(latestInterfaces(unverifiedCurrent).find(row => row.rule === 'fault_duty')!.state, 'INDETERMINATE')
  const historical = latestInterfaces(run, 'changes_0').find(row => row.rule === 'ground_fault')!
  assert.ok(historical.inputs.some(input => fileName(input.cite.doc).endsWith('rev0.pdf')), 'a past revision shows what it saw')
}
console.log('Edge checks passed: revision provenance, current citations, unverified inputs and review chronology.')
const bidNeeds = structuredClone(run)
;(bidNeeds.steps.level as LevelResult).rows[0].cells[0].finding.verdict = 'needs_human'
assert.equal(openItems(bidNeeds).length, items.length + 1)
const changedFinding = (bidNeeds.steps.level as LevelResult).rows[0].cells[0].finding
const changedTarget = findingTarget(bidNeeds, changedFinding)
assert.equal(changedTarget.step, 'level:A')
assert.equal(complianceRows(bidNeeds).find(row => row.step === changedTarget.step)?.data.findings[0].verdict, 'needs_human')
assert.equal(findingKey(changedTarget.step, changedFinding.requirement_id), reviewItems(bidNeeds).find(item => item.key === 'level:A:R001')?.key)

const diff = wordDiff({ ...steps.changes_0.changes[0] })
assert.equal(diff.filter(part => part.kind !== 'added').map(part => part.text).join(' '), 'Sound level shall be 64 dB maximum.')
assert.equal(diff.filter(part => part.kind !== 'removed').map(part => part.text).join(' '), 'Sound level shall be 62 dB maximum.')
assert.deepEqual(diff.filter(part => part.kind === 'removed').map(part => part.text), ['64'])
assert.deepEqual(diff.filter(part => part.kind === 'added').map(part => part.text), ['62'])
assert.equal(revisions(run).length, 2, 'Do not repeat the aggregate')
assert.equal(revisions({ ...run, summary: { ...run.summary, revisions: undefined } })[0].old, null, 'Missing revision sources must not be guessed')
assert.equal(revisions({ ...run, revisions: [{ old: 'private/old.pdf', new: 'private/new.pdf' }] })[0].old, 'old.pdf')
const all = reviewItems(run)
assert.deepEqual(all.map(item => item.key), [
  'interface:fault_duty:t1->msb1', 'interface:ground_fault:t1->msb1',
  'finding:submittal_ours_bid_b:R037', 'finding:submittal_ours_bid_c:R012',
  'finding:submittal_ours_t1_submittal_rev1_substitution:R014', 'dates:t1',
  ...steps.level.award.open_items.map((note: string) => `award:${encodeURIComponent(note)}`),
  'changes_0:stale:R012', 'changes_1:stale:R014',
], 'Review order matches interlock.review, including indeterminate screens before deviations')
// One definition of "needs a person": interlock.review (Python) and this file must give the same keys.
assert.deepEqual(all.map(item => item.key).sort(), JSON.parse(readFileSync(resolve(folder, 'open_items.json'), 'utf8')),
  'reviewItems keys match ui/fixtures/demo_run/open_items.json (written by scripts/refresh_fixture.py)')
const owners = Object.fromEntries(reviewItems(run).map(item => [item.key, item.owner]))
assert.deepEqual(owners, JSON.parse(readFileSync(resolve(folder, 'owners.json'), 'utf8')),
  'reviewItems owners match ui/fixtures/demo_run/owners.json')
{
  // A ledger break-even hold needs the supplier's firm price, as in interlock.review.
  const hold = 'B stays lowest while witness testing total at most USD 13500; above that the award moves to A'
  const level = structuredClone(steps.level) as LevelResult
  level.award = { ...level.award!, state: 'needs_human', open_items: [hold, 'price against delivery: choose between B and A'],
    ledger: [{ bidder: 'B', currency: 'USD', base: 398500, firm: 0, estimate: 0, unknown_items: ['witness testing'], allowances: [], known_total: 398500, notes: [] }] }
  const items = reviewItems({ ...run, steps: { ...steps, level } })
  const held = items.find(item => item.key === `award:${encodeURIComponent(hold)}`)!
  assert.deepEqual([held.owner, held.evidence_needed, held.release_consequence], ['supplier', 'firm price for witness testing', 'award held'])
  assert.equal(items.find(item => item.key === `award:${encodeURIComponent('price against delivery: choose between B and A')}`)?.owner, 'buyer')
}
assert.equal(all[0].priority, 0)
assert.ok(all.some(item => item.priority === 1))
assert.ok(all.every(item => item.reason && item.needs.length))
assert.equal(reviewItems(reviewed).length, all.length)
const resolvedRun = { ...run, reviews: [{ key: all[0].key, decision: 'resolve' as const, note: 'Checked', reviewer: 'Engineer', time: '2026-11-19' }] }
assert.equal(openItems(resolvedRun).length, all.length - 1)
assert.equal(reviewItems(resolvedRun).find(item => item.key === all[0].key)?.review?.note, 'Checked')
assert.equal(openItems({ ...resolvedRun, reviews: [...resolvedRun.reviews, { ...resolvedRun.reviews[0], decision: 'reopen', time: '2026-11-20' }] }).length, all.length)
assert.equal(bidMatrix(run).rows.length, steps.level.rows.length)
assert.equal(bidMatrix(run).rows.filter(row => row.difference).length, 2)
// bids.json now carries prices verified by the service; an unverified one is covered by the cases below.
assert.equal(priceGroups(run).unpriced.length, 0, 'Reference prices are verified')
assert.deepEqual(priceGroups(run).groups[0].bids.map(bid => bid.bidder), ['B', 'C', 'A'])
const mixed = structuredClone(run)
for (const bid of mixed.steps.bids as import('./types.ts').Bid[]) bid.price!.cite.verified = true
assert.deepEqual(priceGroups(mixed).groups[0].bids.map(bid => bid.bidder), ['B', 'C', 'A'])
;(mixed.steps.bids as import('./types.ts').Bid[])[0].price!.unit = 'EUR'
assert.equal(priceGroups(mixed).groups.length, 2, 'Currencies have separate scales')
;(mixed.steps.bids as import('./types.ts').Bid[])[0].price!.cite.verified = false
assert.equal(priceGroups(mixed).unpriced.length, 1)
// The held award still explains the lowest eligible price with its verified source.
assert.equal(reasonParts(run, steps.level.award.reasons[0]).filter(part => part.cite?.verified).length, 1)
const excludedBid = steps.bids.find((bid: import('./types.ts').Bid) => bid.bidder === 'B')
const priceCite = excludedBid.price.cite
const exclusionCite = steps.submittal_ours_bid_b.findings.find((row: import('./types.ts').Finding) => row.requirement_id === 'R037').evidence
assert.equal(reasonParts(run, `B excluded (${fileName(priceCite.doc)} p${priceCite.page}: "${priceCite.quote}") (${fileName(exclusionCite.doc)} p${exclusionCite.page}: "${exclusionCite.quote}")`)
  .filter(part => part.cite?.verified).length, 2, 'Price and exclusion evidence still resolve when a recorded award reason contains both')
const lead = steps.bids[0].lead_time.cite
const deliveryReason = `A delivery on track: submit by 2027-01-01 (${fileName(lead.doc)} p${lead.page}: "${lead.quote}")`
assert.deepEqual(reasonParts(run, deliveryReason).find(part => part.cite)?.cite, lead)
const unverifiedLead = structuredClone(run)
;(unverifiedLead.steps.bids as import('./types.ts').Bid[])[0].lead_time!.cite!.verified = false
assert.equal(reasonParts(unverifiedLead, deliveryReason).find(part => part.cite)?.cite?.verified, false)
assert.equal(reasonParts(run, '(unknown.pdf p1: "invented")')[0].cite?.verified, false)
const identityRun: RunData = { ...empty, steps: { bids: [{ bidder: 'A', doc: 'one/bid.pdf', price: { value: 1, unit: 'USD', cite: { doc: 'one/bid.pdf', page: 1, quote: 'Offered price is 1 USD', verified: true } }, qualifications: [] }] } }
assert.equal(reasonParts(identityRun, 'Price (two/bid.pdf p1: "Offered price is 1 USD")')[1].cite?.verified, false)
assert.equal(reasonParts(identityRun, 'Price (bid.pdf p1: "Offered price is 1 USD")')[1].cite?.verified, true)
;(identityRun.steps.bids as import('./types.ts').Bid[]).push({ bidder: 'B', doc: 'two/bid.pdf', price: null, qualifications: [] })
assert.equal(reasonParts(identityRun, 'Price (bid.pdf p1: "Offered price is 1 USD")')[1].cite?.verified, false)
assert.equal(reasonParts(identityRun, 'Price (one/bid.pdf p1: "Offered price is 1 USD")')[1].cite?.verified, true)
const withContext = reasonParts(identityRun, 'Price (reviewed by engineer) (one/bid.pdf p1: "Offered price is 1 USD")')
assert.equal(withContext[0].text, 'Price (reviewed by engineer) ')
assert.equal(withContext[1].cite?.verified, true)
assert.ok(toolUsage(run).reduce((sum, row) => sum + row.calls, 0) < Object.keys(run.steps).length, 'Aggregate changes are not calls')
assert.deepEqual(runIssues(empty), [])
assert.equal(runIssues({ ...empty, summary: { steps: [{ step: 'extract', tool: 'extract', error: 'No text' }, { step: 'level', skipped: true, reason: 'No bids' }] } }).length, 2)
assert.equal(updatedWords('2026-11-18T14:02:00'), '18 Nov 2026, 14:02')
assert.equal(updatedWords(undefined), '—')
assert.equal(demoName(new Date('2026-11-18T14:02:00')), 'demo-20261118-1402')
console.log('Checks passed: word diff, revisions, inbox order and reviews, bid matrix, prices, citations and run usage.')

for (const change of [...steps.changes_0.changes, ...steps.changes_1.changes]) {
  const parts = wordDiff(change)
  assert.equal(parts.filter(part => part.kind !== 'added').map(part => part.text).join(' '), (change.old?.text ?? change.removed_words).split(/\s+/).filter(Boolean).join(' '))
  assert.equal(parts.filter(part => part.kind !== 'removed').map(part => part.text).join(' '), (change.new?.text ?? change.added_words).split(/\s+/).filter(Boolean).join(' '))
}
const repeated = { ...steps.changes_0.changes[0], old: { page: 1, text: 'a b a' }, new: { page: 2, text: 'a a b' } }
assert.equal(wordDiff(repeated).filter(part => part.kind === 'same').length, 2)
assert.equal(wordDiff({ ...repeated, new: repeated.old }).filter(part => part.kind !== 'same').length, 0)
const longDiff = wordDiff({ ...repeated, old: { page: 1, text: 'old '.repeat(1001) }, new: { page: 1, text: 'new '.repeat(1001) } })
assert.equal(longDiff.filter(part => part.kind === 'removed').length, 1001)
assert.equal(longDiff.filter(part => part.kind === 'added').length, 1001)
// A substitution on another document gets no text diff, but its package re-run still applies.
const refused = chainOnly(run)
;(refused.steps.changes_1 as ChangeResult).same_document = false
assert.equal(latestInterfaces(refused).find(row => row.rule === 'fault_duty')?.result, revisedFault)
const failed = chainOnly(run)
;(failed.steps.changes_1 as ChangeResult).error = 'ours tool unavailable'
assert.equal(latestInterfaces(failed).find(row => row.rule === 'fault_duty')?.result, 57.7)
const later = chainOnly(run)
later.steps.changes_2 = structuredClone(later.steps.changes_1)
;(later.steps.changes_2 as ChangeResult).rerun[0].result = 50
assert.equal(latestInterfaces(later).find(row => row.rule === 'fault_duty')?.result, 50)
assert.equal(latestInterfaces(later, 'changes_1').find(row => row.rule === 'fault_duty')?.result, revisedFault, 'A revision link selects the result at that revision')
const chronological = { ...run, steps: { changes_10: steps.changes_1, changes_2: steps.changes_0 } }
assert.deepEqual(revisions(chronological).map(row => row.key), ['changes_2', 'changes_10'])
const levelOnly = { ...run, steps: { extract: steps.extract, level: steps.level } }
assert.equal(complianceRows(levelOnly).length, 3)
const target = findingTarget(levelOnly, steps.level.rows[0].cells[1].finding)
assert.equal(target.step, 'level:B')
assert.equal(complianceRows(levelOnly).find(row => row.step === target.step)?.data.findings[0].requirement_id, target.req)
const sharedDoc = structuredClone(levelOnly)
const sharedCells = (sharedDoc.steps.level as LevelResult).rows[0].cells
sharedCells[1].finding.doc = sharedCells[0].finding.doc
sharedCells[1].finding.verdict = 'needs_human'
sharedCells[1].finding.reason = 'Confirm the second bidder response.'
assert.equal(findingTarget(sharedDoc, sharedCells[1].finding).step, 'level:B')
assert.equal(complianceRows(sharedDoc).find(row => row.step === 'level:B')?.data.findings[0].verdict, 'needs_human')
const gaps = structuredClone(run)
;(gaps.steps.level as LevelResult).rows[0].shared_gap = true
assert.ok(bidMatrix(gaps).rows[0].difference)
const absentCell = structuredClone(run)
;(absentCell.steps.level as LevelResult).rows[0].cells.pop()
assert.ok(bidMatrix(absentCell).rows[0].difference)
const zeroPrice = structuredClone(mixed)
const zeroBid = (zeroPrice.steps.bids as import('./types.ts').Bid[])[0]
zeroBid.price!.cite.verified = true
zeroBid.price!.value = 0
assert.equal(priceGroups(zeroPrice).groups.find(group => group.unit === 'EUR')?.bids[0].price?.value, 0)
zeroBid.price!.unit = 'unknown'
assert.equal(priceGroups(zeroPrice).unpriced.length, 1)
zeroBid.price = null
assert.equal(priceGroups(zeroPrice).unpriced.length, 1)
assert.equal(errorCount({ steps: [{ step: 'extract', error: 'No text' }, { step: 'level', skipped: 'No bids' }] }), 1)
assert.equal(runIssues({ ...empty, summary: { steps: [{ step: 'level', skipped: 'No bids' }] } })[0].reason, 'No bids')
assert.equal(openItems({ ...run, reviews: [{ key: all[0].key, decision: 'accept', note: '', reviewer: '', time: '2026-11-19' }] }).length, all.length, 'Compliance acceptance is separate from inbox resolution')
const outOfOrder = { ...resolvedRun, reviews: [{ ...resolvedRun.reviews[0], decision: 'reopen' as const, time: '2026-11-18' }, ...resolvedRun.reviews] }
assert.equal(openItems(outOfOrder).length, all.length - 1)
const eight = structuredClone(levelOnly)
for (const row of (eight.steps.level as LevelResult).rows) row.cells = Array.from({ length: 8 }, (_, index) => ({ ...row.cells[index % row.cells.length], bidder: String(index) }))
assert.equal(bidMatrix(eight).bidders.length, 8)
console.log('Edge checks passed: repeated/added/removed words, refused revisions, level-only links, shared gaps, absent cells, unknown units, zero prices and skipped steps.')

assert.deepEqual(rows.map(row => row.name), ['msb1', 't1'])
const currentT1 = rows.find(row => row.name === 't1')!
assert.equal(fileName(currentT1.doc), 'ours_t1_submittal_rev1_substitution.pdf')
assert.equal(currentT1.replaces, 'ours_t1_submittal_rev0.pdf')
assert.equal(currentT1.counts.deviates, 1)
assert.equal(packages(refused).find(row => row.name === 't1')?.replaces, 'ours_t1_submittal_rev0.pdf', 'A substitution on another document still replaces the package')
assert.equal(packages(failed).find(row => row.name === 't1')?.replaces, undefined, 'A failed revision cannot replace a package')
const withoutNew = structuredClone(run)
delete withoutNew.steps.submittal_ours_t1_submittal_rev1_substitution
assert.equal(fileName(packages(withoutNew).find(row => row.name === 't1')!.doc), 'ours_t1_submittal_rev0.pdf')
assert.equal(complianceRows(run).length, 6, 'Old revisions and bids stay inspectable')
assert.equal(items[0].title, `Fault duty t1 → msb1: ${revisedFault} kA against a 65 kA rating`)
assert.ok(items.some(item => item.title === 'Bid C: sound level 66 dB, required ≤ 64 dB'))
assert.ok(items.every(item => !/^(R|U)\d{3}/.test(item.title)))
assert.equal(items.filter(item => item.tool === 'Changes').length, 2, 'Both stale repoints are decisions')
assert.equal(items.filter(item => item.tool === 'Dates').length, 1)
assert.deepEqual(runNotes(run).find(group => group.step === 'extract')?.notes.length ?? 0,
  (steps.extract as import('./types.ts').ExtractResult).needs_human.length, 'every extraction note is a run note')
assert.ok(runNotes(run).some(group => group.notes.some(note => note.includes('Guaranteed minimum impedance'))))
assert.deepEqual(runNotes(empty), [])
const decisions = structuredClone(run)
;(decisions.steps.submittal_ours_bid_a as import('./types.ts').SubmittalResult).findings[0].verdict = 'needs_human'
;(decisions.steps.level as LevelResult).award = { state: 'needs_human', bidder: null, reasons: [], open_items: ['Confirm qualifications'], confidence: 0 }
;(decisions.steps.changes_0 as ChangeResult).addendum_like = true
;(decisions.steps.changes_0 as ChangeResult).needs_human = ['Confirm addendum instructions']
;(decisions.steps.extract as import('./types.ts').ExtractResult).needs_human = ['Confirm extraction coverage']
;(decisions.steps.interfaces as { results: InterfaceResult[] }).results.find(row => row.rule === 'voltage_match')!.state = 'INDETERMINATE'
const decisionItems = reviewItems(decisions)
assert.ok(decisionItems.some(item => item.key === 'changes_0:handoff'))
assert.ok(decisionItems.some(item => item.key.startsWith('award:')))
assert.deepEqual(decisionItems.map(item => item.priority), [...decisionItems.map(item => item.priority)].sort((a, b) => a - b))
assert.deepEqual(new Set(decisionItems.map(item => item.priority)), new Set([0, 1, 2, 3, 4, 5, 6]))
const notesOnly = structuredClone(run)
notesOnly.steps = { extract: notesOnly.steps.extract, package_t1: notesOnly.steps.submittal_ours_t1_submittal_rev1_substitution }
assert.deepEqual(openItems(notesOnly), [])
const extraction = notesOnly.steps.extract as import('./types.ts').ExtractResult
const note = 'Check coverage: α / unit?'
extraction.needs_human = [note, note]
extraction.coverage.unaccounted = ['7', '7']
notesOnly.steps.level = { ...steps.level, rows: [], award: { state: 'needs_human', bidder: null, reasons: [], open_items: [note, 'Another award decision'], confidence: 0 } }
assert.deepEqual(reviewItems(notesOnly).map(item => [item.key, item.tool]), [
  ['award:Another%20award%20decision', 'Bids'],
  [`award:${encodeURIComponent(note)}`, 'Extraction'],
  ['extract:text%20unit%207%20was%20not%20accounted%20for', 'Extraction'],
], 'Extraction notes are unique, use browser encoding and retain a matching award key')
assert.equal(reviewItems(notesOnly)[1].title, 'Confirm specification coverage')
assert.equal(reviewItems(notesOnly)[1].where, fileName(extraction.doc))
delete notesOnly.steps.level
assert.equal(reviewItems(notesOnly)[0].key, `extract:${encodeURIComponent(note)}`)
extraction.needs_human = []
extraction.coverage.unaccounted = []
assert.equal(runNotes(notesOnly).length, 1 + ((notesOnly.steps.extract as import('./types.ts').ExtractResult).needs_human.length ? 1 : 0))
const missingOnly = structuredClone(levelOnly)
;(missingOnly.steps.level as LevelResult).award = null
for (const row of (missingOnly.steps.level as LevelResult).rows) for (const cell of row.cells) cell.finding.verdict = 'missing'
assert.deepEqual(openItems(missingOnly), [], 'Missing findings and shared gaps without an action are not standalone decisions')
// Missing findings become decisions only with a non-blank action. Findings for a supplier/clause
// stay together even across documents and tools, with the group's most urgent priority first.
const grouped = structuredClone(empty)
const baseFinding = steps.submittal_ours_bid_a.findings[0]
const finding = (doc: string, verdict: import('./types.ts').Verdict, needs: string[]) => ({ ...baseFinding, doc, verdict, needs })
grouped.steps.bids = [
  { bidder: 'A', doc: 'a-old.pdf', price: null, qualifications: [] },
  { bidder: 'A', doc: 'a-new.pdf', price: null, qualifications: [] },
  { bidder: 'B', doc: 'b.pdf', price: null, qualifications: [] },
]
for (const [step, row] of [
  ['a_old', finding('a-old.pdf', 'missing', [' ', 'Confirm the response'])],
  ['b', finding('b.pdf', 'deviates', [])],
  ['a_new', finding('a-new.pdf', 'deviates', [])],
  ['blank', finding('other.pdf', 'missing', ['\t'])],
] as const) grouped.steps[`submittal_${step}`] = { ...steps.submittal_ours_bid_a, findings: [row] }
grouped.steps.level = { ...steps.level, award: null, rows: [{ requirement_id: 'R001', shared_gap: false, cells: [
  { bidder: 'A', finding: finding('level-only.pdf', 'needs_human', []) },
  { bidder: 'C', finding: finding('c.pdf', 'missing', ['Request supplier evidence']) },
] }] }
assert.deepEqual(reviewItems(grouped).map(item => item.key), [
  'finding:submittal_a_old:R001', 'finding:submittal_a_new:R001', 'level:A:R001',
  'finding:submittal_b:R001', 'level:C:R001',
])
assert.deepEqual(reviewItems(grouped)[0].needs, ['Confirm the response'])
const expectedLabels = { sccr_ka: 'Short-circuit rating', kva: 'Capacity', kva_rating: 'Capacity', impedance_pct: 'Impedance', impedance_min_pct: 'Guaranteed minimum impedance', secondary_v: 'Secondary voltage', primary_v: 'Primary voltage', voltage_v: 'Voltage', main_breaker_a: 'Main breaker', phases: 'Phases', wires: 'Wires', hz: 'Frequency', mca_a: 'Minimum circuit ampacity', mocp_a: 'Maximum overcurrent protection', ampacity_a: 'Conductor ampacity', ocpd_a: 'Feeder breaker', fault_mva: 'Utility fault level', fault_duty: 'Fault duty', voltage_match: 'Voltage match', secondary_protection: 'Secondary protection', ups_bypass: 'UPS bypass', chiller_feeder: 'Chiller feeder', not_screened: 'Not screened', winding_material: 'Winding material', tolerance_pct: 'Tolerance %', nominal_kva: 'Nominal kVA', nominal_kv: 'Nominal kV', fault_ka: 'Fault kA', bypass_hz: 'Bypass Hz' }
for (const [parameter, expected] of Object.entries(expectedLabels)) assert.equal(label(parameter), expected)
assert.equal(label('kva'), 'Capacity')
assert.equal(projectName(run.summary, 'ours_spec.pdf'), run.summary.project)
assert.equal(projectName({}, 'private/ours_spec.pdf'), 'ours_spec.pdf')
assert.equal(updatedWords('2026-11-18T01:46:00'), '18 Nov 2026, 01:46')
assert.equal(replayed(run.summary, run.steps), true)
assert.equal(replayed({ cost_usd: 0 }), false)
assert.equal(replayed({ cost_usd: 0, cache_hits: 2 }), true)
const paid = structuredClone(run)
;(paid.steps.extract as import('./types.ts').ExtractResult).run.cost_usd = 1
assert.equal(replayed(paid.summary, paid.steps), false, 'A mixed live/replayed run is not labelled as fully replayed')
assert.equal(runCost({ ...run.summary, original_cost_usd: 1.25 }, run.steps), 'Replayed from recorded answers · Recording: USD 1.250')
const unknownCost = structuredClone(run)
;(unknownCost.steps.extract as import('./types.ts').ExtractResult).run.cost_known = false
assert.equal(runCost(unknownCost.summary, unknownCost.steps), 'unknown (price not set)')
assert.equal(runCost({ cost_usd: 0, cost_known: false }), 'unknown (price not set)')
assert.equal(runCost({ cost_usd: 0, cost_known: true }), 'USD 0.000')
assert.equal(toolUsage(unknownCost).find(row => row.tool === 'extract_requirements')?.costKnown, false)
assert.equal(runCost({}, {}), '—')
assert.equal(runCost(run.summary, run.steps), 'Replayed from recorded answers')
console.log('Checks passed: decision-only queue and priority, run notes, current packages, bid separation, human labels, project/date and replay accounting.')

const legacy = structuredClone(run)
delete legacy.steps.reverify
delete legacy.steps.scorecard
assert.ok(run.steps.reverify && run.steps.scorecard)
for (const derive of [toolUsage, runNotes, runIssues, submittals, revisions, packages, latestInterfaces, reviewItems]) {
  assert.deepEqual(derive(run), derive(legacy), `${derive.name} ignores proof files`)
}
assert.equal(errorCount(run.summary, run.steps), errorCount(legacy.summary, legacy.steps), 'Proof files do not change fixture error counts')
assert.equal(runCost(run.summary, run.steps), runCost(legacy.summary, legacy.steps))
const proofDiagnostics = structuredClone(run)
for (const key of ['reverify', 'scorecard']) {
  Object.assign(proofDiagnostics.steps[key], { error: 'Proof needs review', run: { tool: key, model: 'ours', cost_usd: 50, seconds: 20, cache_hits: 0, log_id: key }, needs_human: ['Check the proof'] })
}
proofDiagnostics.summary.steps = [...(run.summary.steps ?? []), { step: 'reverify', error: 'Proof needs review' }, { step: 'scorecard', error: 'Proof needs review' }]
assert.deepEqual(toolUsage(proofDiagnostics), toolUsage(legacy), 'Proof metadata must never masquerade as tool usage')
assert.deepEqual(runNotes(proofDiagnostics), runNotes(legacy))
assert.deepEqual(runIssues(proofDiagnostics), runIssues(legacy))
assert.equal(errorCount(proofDiagnostics.summary, proofDiagnostics.steps), errorCount(legacy.summary, legacy.steps))
assert.equal(runCost(proofDiagnostics.summary, proofDiagnostics.steps), runCost(legacy.summary, legacy.steps), 'Proof metadata cannot change the cost cell')
console.log('Accounting checks passed: tool usage, error counts, notes, submittals, changes and replay costs ignore proof files.')


// Formatting preserves zero, missing values and rule-specific units.
const { interfaceUnit, interfaceValue } = await import('./derive.ts')
const displayRow = latestInterfaces(run)[0]
assert.equal(interfaceValue({ ...displayRow, result: 67.8, limit: 65 }), '67.8 / 65 kA')
assert.equal(interfaceValue({ ...displayRow, rule: 'generator_ats', result: 5.01, limit: 42 }), '5.01 / 42 kA')
assert.equal(interfaceValue({ ...displayRow, rule: 'secondary_protection', result: 4000, limit: 5000 }), '4,000 / 5,000')
assert.equal(interfaceValue({ ...displayRow, result: 0, limit: 0 }), '0 / 0 kA')
assert.equal(interfaceValue({ ...displayRow, state: 'INDETERMINATE', result: null }), 'inputs missing')
assert.equal(interfaceValue({ ...displayRow, state: 'PASS', result: null, limit: null }), 'no numeric limit')
assert.equal(interfaceValue({ ...displayRow, state: 'PASS', limit: null }), 'no numeric limit')
console.log('Formatting checks passed: units, numeric limits, zero and missing inputs.')
for (const rule of ['fault_duty', 'generator_ats'] as const) assert.equal(interfaceUnit(rule), 'kA')
for (const rule of ['secondary_protection', 'voltage_match', 'ups_bypass', 'chiller_feeder', 'ground_fault', 'not_screened'] as const) {
  assert.equal(interfaceUnit(rule), '')
}

const { validStep } = await import('../api/validate.ts')
assert.equal(validStep('interfaces', { run: { tool: 'interfaces' }, results: [{
  rule: 'not_screened', from_package: 'msb1', to_package: 'ups1', state: 'INDETERMINATE', inputs: [],
  calc: '', assumptions: [], needs: ['engineer checks'], action: '', confidence: 0.95,
}] }), true, 'validate accepts a not_screened row')

// Boolean inputs are answers, and screening summaries never call them UI screens.
const { inputValue, interfaceFinding } = await import('./derive.ts')
assert.equal(inputValue(0, 'bool'), 'No')
assert.equal(inputValue(1, 'bool'), 'Yes')
assert.equal(inputValue(2, 'bool'), 'Needs a person')
assert.equal(inputValue(NaN, 'bool'), 'Needs a person')
assert.equal(inputValue(65, 'kA'), '65 kA')
assert.equal(inputValue(4000, 'A'), '4,000 A')
assert.equal(inputValue(0, 'V'), '0 V')
assert.equal(inputValue(3, 'count'), '3 count')
assert.match(interfaceFinding(1, 4), /1 of 4 interface screenings needs an engineer's review/)
assert.match(interfaceFinding(0, 4), /0 of 4 interface screenings need/)
assert.match(interfaceFinding(2, 4), /2 of 4 interface screenings need/)
assert.match(interfaceFinding(1, 1), /1 of 1 interface screening needs/)
assert.match(interfaceFinding(0, 0), /0 of 0 interface screenings need/)
console.log('Formatting checks passed: boolean answers, units, zero and screening plurals.')
const { runLabel } = await import('./derive.ts')
assert.equal(runLabel({ project: 'Example', updated: '2026-11-18T14:02:00' }), 'Example · 18 Nov 2026, 14:02')
assert.equal(runLabel({ project: 'Example' }), 'Example')

// Urgency, delivery trade-offs and recordings before the schedule extension.
const dateRow = (item: string, state: DateResult['state'], rank?: number): DateResult => ({
  item, state, rank, order_by_earliest: '2026-11-01', order_by_latest: '2026-11-21',
  spare_days_min: state === 'on_track' ? 2 : -10, spare_days_max: state === 'past_order_by' ? -2 : 10,
  calc: 'earliest: 2027-06-01 - ceil(20 weeks * 7); latest: 2027-06-01 - ceil(18 weeks * 7)',
  submit_by: '2026-11-01', approve_by: '2026-12-01', cycles: 2,
  drivers: ['Manufacture: 140 days', 'Review: 28 days'], action: `Submit ${item} now.`,
})
const scheduleRun: RunData = { ...empty, steps: { dates: {
  run: steps.dates.run, error: null, results: [dateRow('Later', 'at_risk', 3), dateRow('Urgent', 'past_order_by', 1), dateRow('Ready', 'on_track', 2)],
} satisfies DateRun } }
assert.deepEqual(scheduleRows(scheduleRun).map(row => row.item), ['Urgent', 'Ready', 'Later'])
assert.deepEqual((scheduleRun.steps.dates as DateRun).results.map(row => row.item), ['Later', 'Urgent', 'Ready'], 'Sorting does not mutate a saved run')
assert.deepEqual(openItems(scheduleRun).map(row => row.title), ['Urgent: Submit Urgent now.', 'Later: Submit Later now.'], 'Review queue lists dates by urgency rank, as the backend does')
assert.equal(requiredOnSite(dateRow('Ready', 'on_track')), '2027-06-01')
assert.equal(requiredOnSite({ ...dateRow('Ready', 'on_track'), calc: 'required_on_site: 2027-05-01' }), '2027-05-01')
assert.equal(requiredOnSite({ ...dateRow('Ready', 'on_track'), calc: 'No stated site date; evaluated 2026-11-19' }), 'not computed')
assert.equal(requiredOnSite({ ...dateRow('Ready', 'on_track'), calc: 'earliest: 2027-05-01 - 20; latest: 2027-06-01 - 10' }), 'not computed')
const legacyDate = dateRow('Old', 'at_risk')
for (const key of ['approve_by', 'submit_by', 'cycles', 'drivers', 'action', 'rank'] as const) delete legacyDate[key]
const oldSchedule = { ...empty, steps: { dates: { run: steps.dates.run, error: null, results: [legacyDate] } } }
assert.equal(scheduleRows(oldSchedule)[0].item, 'Old')
assert.equal(openItems(oldSchedule)[0].title, 'Old: not computed')
assert.deepEqual(scheduleRows(empty), [])
const tradeoff: RunData = structuredClone(run)
const tradeLevel = tradeoff.steps.level as LevelResult
tradeLevel.award = { state: 'needs_human', bidder: null, reasons: ['Price against delivery requires a person.'], open_items: ['Choose price or earlier delivery.'], confidence: .95 }
const priced = priceGroups(tradeoff).groups[0].bids.slice(0, 2)
tradeLevel.delivery = priced.map((bid, i) => dateRow(bid.bidder, i ? 'on_track' : 'past_order_by', i + 1))
assert.equal(deliveryOptions(tradeoff).length, 2)
tradeLevel.award.state = 'recommend'
assert.deepEqual(deliveryOptions(tradeoff), [])
tradeLevel.award.state = 'needs_human'
tradeLevel.delivery = tradeLevel.delivery.map(row => ({ ...row, state: 'at_risk' }))
assert.deepEqual(deliveryOptions(tradeoff), [])
delete tradeLevel.delivery
assert.deepEqual(deliveryOptions(tradeoff), [])
const namedFinding = complianceRows(run).flatMap(source => source.data.findings).find(row => row.verdict !== 'complies')!
const findingDate = { ...dateRow('Finding', 'at_risk'), drivers: [`Review ${namedFinding.requirement_id}: 28 days`] }
assert.ok(scheduleFindings(run, findingDate).some(row => row.finding.requirement_id === namedFinding.requirement_id))
assert.deepEqual(scheduleFindings(run, { ...findingDate, drivers: ['Review unknown-id: 28 days'] }), [])
assert.deepEqual(scheduleScreens(run, { ...findingDate, drivers: ['1 resubmittal(s) for open findings R013, fault duty screen t1->msb1 (21 days)'] }).map(row => row.rule), ['fault_duty'])
assert.deepEqual(scheduleScreens(run, findingDate), [])
assert.equal(parseRoute(href('ours', 'schedule'))?.screen, 'schedule')
console.log('Derive checks passed: three states, rank, action, stated dates, finding links, trade-off and old runs.')

// Batch B: extracted display rules preserve their boundary and empty-input cases.
import { awardText, percent, scoreValue, savedCost, mergeDiffRun, interfaceLabel, stripPrefix,
  selectInterface, worstState, packageRecords, spareDays, itemTarget, coverageText, modelLabel,
  complianceSelection, bidsOf, levelOf, clock, short, tokens, live, cost } from './derive.ts'
import { stamp } from './project.ts'
import type { Change, ScoreMetric, TraceRecord } from './types.ts'
assert.equal(awardText('398500 USD; R013: deviates: model reading: deviates; check'), 'USD 398,500; R013 deviates \u00b7 check')
assert.equal(awardText('R001: missing: check'), 'R001 missing \u00b7 check')
assert.equal(awardText('No priced bid'), 'No priced bid')
assert.equal(percent(null), 'not run')
assert.equal(percent(0), '0%')
assert.equal(percent(.125), '12.5%')
const metric = (value: ScoreMetric['value'], target = '%', id = 'A1'): ScoreMetric => ({ id, value, target, outcome: '', status: 'PASS', reason: '' })
assert.equal(scoreValue(metric(.5)), '50%')
assert.equal(scoreValue(metric(2, 'count')), '2')
assert.equal(scoreValue(metric(null)), 'not run')
assert.equal(scoreValue(metric('recorded')), 'recorded')
assert.equal(scoreValue(metric({ yes: .5 })), 'yes 50%')
assert.equal(scoreValue(metric(0, '', 'B2')), 'see per-tool table')
assert.equal(savedCost({ id: 'x', cost_usd: 0 }, undefined), 'Checking recorded answers\u2026')
assert.equal(savedCost({ id: 'x', cost_usd: 0 }, undefined, 'unavailable'), 'Cost unavailable \u00b7 replay status unavailable')
assert.equal(savedCost({ id: 'x', cost_usd: 2 }, undefined), 'USD 2.000')
assert.equal(savedCost({ id: 'x', cost_usd: 0 }, { ...empty, summary: { cost_usd: 0 } }), 'USD 0.000')
assert.deepEqual(mergeDiffRun({ old: { text: 'old two words', page: 1 }, new: { text: 'new two words', page: 1 }, removed_words: '', added_words: '' } as Change), [
  { kind: 'removed', text: 'old' }, { kind: 'added', text: 'new' }, { kind: 'same', text: 'two words' },
])
assert.equal(interfaceLabel('fault_duty:t1->msb'), 'Fault duty t1 \u2192 msb')
assert.equal(interfaceLabel('fault_duty'), 'Fault duty ')
assert.equal(stripPrefix('model reading: deviates; check source'), 'check source')
assert.equal(stripPrefix('check model reading: deviates; source'), 'check model reading: deviates; source')
assert.equal(selectInterface([], null, null), undefined)
assert.equal(selectInterface(interfaces, interfaceKey(interfaces[1]), interfaceKey(interfaces[0])), interfaces[1])
assert.equal(selectInterface(interfaces, 'absent', interfaceKey(interfaces[0])), interfaces[0])
assert.equal(selectInterface(interfaces, null, null)?.state, 'INVESTIGATE')
assert.equal(worstState([]), undefined)
assert.equal(worstState(interfaces)?.state, 'INVESTIGATE')
assert.deepEqual(packageRecords(empty), [])
assert.ok(packageRecords(run).length)
assert.equal(spareDays({ spare_days_min: -2, spare_days_max: 0 } as DateResult), '\u22122 to +0 spare days')
assert.equal(coverageText(undefined), '\u2014')
assert.equal(coverageText(null, 'missing'), 'missing')
assert.equal(coverageText({ accounted: 0, units: 0 } as import('./types.ts').ExtractResult['coverage']), '0 of 0 text units accounted for')
assert.equal(modelLabel({ provider: 'local', model: null, key_set: false, offline: false }), 'Replay \u00b7 no model')
assert.equal(modelLabel({ provider: 'local', model: 'x', key_set: true, offline: true }), 'Replay \u00b7 no model')
assert.equal(modelLabel({ provider: 'local', model: null, key_set: true, offline: false }), 'Model unavailable \u00b7 key set')
assert.equal(modelLabel({ provider: 'local', model: 'x', key_set: true, offline: false }), 'x \u00b7 key set')
assert.equal(modelLabel({ provider: 'local', model: 'x', key_set: true, offline: false, private: true }), 'x \u00b7 key set \u00b7 private')
assert.equal(modelLabel({ provider: 'local', model: 'x', key_set: true, offline: true, private: true }), 'Replay \u00b7 no model \u00b7 private')
for (const [item, screen] of [
  [{ ...all[0], step: 's', requirement: 'R1' }, 'compliance'],
  [{ ...all[0], step: undefined, requirement: undefined, key: 'interface:rule:a->b' }, 'interfaces'],
  [{ ...all[0], step: undefined, requirement: undefined, key: 'dates:a' }, 'schedule'],
  [{ ...all[0], step: undefined, requirement: undefined, key: 'other' }, 'needs'],
] as const) assert.ok(itemTarget('ours', item).includes(`/ours/${screen}`))
assert.equal(complianceSelection(empty, new URLSearchParams(), { requirement: null }).selected, undefined)
const selectedCompliance = complianceSelection(run, new URLSearchParams(), { requirement: null })
assert.equal(selectedCompliance.current, selectedCompliance.rows[0])
assert.equal(selectedCompliance.selected, selectedCompliance.findings[0])
const pickedCompliance = complianceSelection(run, new URLSearchParams({ step: selectedCompliance.current.step, req: selectedCompliance.findings.at(-1)!.requirement_id, verdict: 'complies' }), { requirement: null })
assert.equal(pickedCompliance.folded, false)
assert.ok(pickedCompliance.findings.every(row => row.verdict === 'complies'))
assert.deepEqual(bidsOf(empty), [])
assert.equal(levelOf(empty), undefined)
assert.equal(bidsOf(run), run.steps.bids)
assert.equal(levelOf(run), run.steps.level)
assert.equal(latestInterfaces(run), latestInterfaces(run), 'same immutable snapshot reuses interface derivation')
assert.notEqual(latestInterfaces({ ...run }), latestInterfaces(run), 'new snapshots are recomputed')
assert.equal(stamp(new Date(2026, 0, 2, 3, 4)), '202601020304')
assert.equal(stamp(new Date(2026, 0, 2, 3, 4), '-'), '20260102-0304')
assert.equal(short(null), '\u2014')
assert.equal(short('1234567890123456'), '1234567890')
const traceModel = { kind: 'model', time: '2026-01-01', seconds: 0, cost_usd: .1, error: null } as TraceRecord
assert.deepEqual(tokens([]), [0, 0])
assert.deepEqual(tokens([{ ...traceModel, input_tokens: 3 }, { ...traceModel, output_tokens: 2 }]), [3, 2])
assert.deepEqual(live([{ ...traceModel, cached: true }]), [])
assert.equal(cost([]), 'replayed, no cost')
assert.equal(cost([{ ...traceModel, cached: true }]), 'replayed, no cost')
assert.equal(cost([{ ...traceModel, cost_known: false }]), 'unknown (price not set)')
assert.equal(cost([traceModel]), 'USD 0.100')
assert.equal(clock(Date.UTC(2026, 0, 2)), new Date(Date.UTC(2026, 0, 2)).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }))
console.log('Batch B domain checks passed: extracted display rules, selections, empty inputs and snapshot caches.')

const passedInterface = { ...interfaces[0], state: 'PASS' as const }
const unknownInterface = { ...interfaces[0], state: 'INDETERMINATE' as const }
assert.equal(worstState([passedInterface, unknownInterface]), unknownInterface)
assert.equal(worstState([passedInterface]), passedInterface)
assert.equal(selectInterface([passedInterface], null, null), passedInterface)
assert.deepEqual(mergeDiffRun({ old: null, new: null, removed_words: '', added_words: '' } as Change), [])
assert.deepEqual(mergeDiffRun({ old: null, new: { page: 1, text: 'two new words' }, removed_words: '', added_words: '' } as Change), [{ kind: 'added', text: 'two new words' }])
assert.equal(savedCost({ id: 'x', cost_usd: 0 }, { ...empty, summary: { cost_usd: 2 } }, 'unavailable'), 'USD 2.000')

const mutableRun = structuredClone(run)
const cachedInterfaces = latestInterfaces(mutableRun)
;(mutableRun.steps.interfaces_current as InterfaceRun).results[0].action = 'OURS changed screening action'
assert.notEqual(latestInterfaces(mutableRun), cachedInterfaces, 'in-place interface edits invalidate cached derivations')
assert.equal(latestInterfaces(mutableRun)[0].action, 'OURS changed screening action')
const beforeAwardItems = reviewItems(mutableRun).length
;(mutableRun.steps.level as LevelResult).award!.open_items.push('OURS new decision')
assert.ok(reviewItems(mutableRun).length > beforeAwardItems, 'in-place step edits update decision counts')
assert.equal(itemTarget('ours', { ...all[0], requirement: 'R1', step: undefined, pkg: 'p1' }, 'needs'), href('ours', 'compliance', { step: '', pkg: 'p1', req: 'R1' }))
assert.equal(itemTarget('ours', { ...all[0], requirement: undefined, step: undefined, key: 'change', tool: 'Changes' }, 'needs'), href('ours', 'changes'))
