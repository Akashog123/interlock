import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileName, interfaceKey, latestInterfaces, latestReview, packages, openItems, projectFinding, studyRequest, verdictCounts, signed, wordDiff, reviewItems, revisions, bidMatrix, priceGroups, toolUsage, runIssues, reasonParts, updatedWords, demoName, errorCount, complianceRows, findingTarget, findingKey } from './derive.ts'
import type { RunData, InterfaceResult, ChangeResult, LevelResult } from './types.ts'
import { href, parseRoute } from './router.ts'

const folder = resolve(process.env.UI_REFERENCE ?? 'fixtures/demo_run')
const files = readdirSync(folder).filter(name => name.endsWith('.json'))
const steps = Object.fromEntries(files.filter(name => name !== 'summary.json').map(name =>
  [name.slice(0, -5), JSON.parse(readFileSync(resolve(folder, name), 'utf8'))]))
const run: RunData = { id: 'reference', summary: JSON.parse(readFileSync(resolve(folder, 'summary.json'), 'utf8')), steps, reviews: [] }
const rows = packages(run)
assert.ok(rows.length > 0)
for (const row of rows) assert.deepEqual(row.counts, steps[row.step].counts, row.step)
const interfaces = latestInterfaces(run)
assert.equal(interfaces.length, 3)
assert.equal(interfaces.find(r => r.rule === 'fault_duty')?.result, 67.8)
assert.equal(interfaces.find(r => r.rule === 'fault_duty')?.state, 'INVESTIGATE')
assert.match(interfaces.find(r => r.rule === 'fault_duty')?.revision ?? '', /rev1_substitution.pdf/)
assert.equal(interfaces.find(r => r.rule === 'voltage_match')?.revision, 'unchanged after revision')
const sourceKeys = new Set([...(steps.interfaces.results as InterfaceResult[]), ...(steps.changes.rerun as InterfaceResult[])].map(interfaceKey))
for (const row of interfaces) assert.ok(sourceKeys.has(interfaceKey(row)))
const items = openItems(run)
assert.equal(new Set(items.map(item => item.key)).size, items.length)
const parts = Map.groupBy(items, item => item.tool)
assert.equal(items.length, [...parts.values()].reduce((sum, part) => sum + part.length, 0))
assert.ok(items.some(item => item.title.includes('winding material')))
assert.deepEqual(new Set(interfaces.map(interfaceKey)), sourceKeys)
assert.ok(items.some(item => item.text.includes('no text layer')))
assert.ok(projectFinding(run).includes('1 interface needs a fault-study update'))
assert.ok(projectFinding(run).includes('award recommended: A'))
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
revised.steps.changes_0 = aggregate
revised.steps.changes_1 = { ...aggregate, rerun: [], untouched: [interfaceKey(aggregate.rerun[0])] }
Object.assign(revised.steps.interfaces, { study_update_request: 'Superseded request: 57.7 kA' })
assert.match(studyRequest(revised), /67.8 kA/)
assert.doesNotMatch(studyRequest(revised), /Superseded/)
const cleared = structuredClone(run)
Object.assign(cleared.steps.interfaces, { results: (cleared.steps.interfaces as { results: InterfaceResult[] }).results.map(row => ({ ...row, state: 'INVESTIGATE' })), study_update_request: 'Superseded request includes a cleared interface.' })
;(cleared.steps.changes_1 as ChangeResult).rerun[0].state = 'PASS'
assert.doesNotMatch(studyRequest(cleared), /Superseded/)
const unverified = structuredClone(run)
;(unverified.steps.changes_1 as ChangeResult).rerun[0].inputs[0].cite.verified = false
const screened = latestInterfaces(unverified).find(row => row.rule === 'fault_duty')!
assert.equal(screened.state, 'INDETERMINATE')
assert.equal(screened.result, null)
assert.equal(screened.calc, '')
const zero = structuredClone(run)
;(zero.steps.changes_1 as ChangeResult).rerun[0].result = 0
;(zero.steps.changes_1 as ChangeResult).rerun[0].margin_pct = 0
assert.equal(latestInterfaces(zero).find(row => row.rule === 'fault_duty')?.result, 0)
assert.equal(signed(latestInterfaces(zero).find(row => row.rule === 'fault_duty')?.margin_pct), '+0')
assert.equal(latestReview([
  { key: 'test', decision: 'override', time: '2026-11-19', note: '', reviewer: '' },
  { key: 'test', decision: 'accept', time: '2026-11-18', note: '', reviewer: '' },
], 'test')?.decision, 'override')
console.log('Edge checks passed: revision provenance, unverified inputs and review chronology.')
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
assert.equal(revisions(run)[0].old, null, 'Missing revision sources must not be guessed')
assert.equal(revisions({ ...run, revisions: [{ old: 'private/old.pdf', new: 'private/new.pdf' }] })[0].old, 'old.pdf')
const all = reviewItems(run)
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
// Bid B's exclusion cites its price and the excluded finding; both are verified now.
assert.equal(reasonParts(run, steps.level.award.reasons[1]).filter(part => part.cite?.verified).length, 2)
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
assert.match(updatedWords('2026-11-18T14:02:00', new Date('2026-11-18T15:00:00')), /^Today 14:02$/)
assert.equal(updatedWords(undefined), '—')
assert.equal(demoName(new Date('2026-11-18T14:02:00')), 'demo-20261118-1402')
console.log('T18 checks passed: word diff, revisions, inbox order and reviews, bid matrix, prices, citations and run usage.')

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
const refused = structuredClone(run)
;(refused.steps.changes_1 as ChangeResult).same_document = false
assert.equal(latestInterfaces(refused).find(row => row.rule === 'fault_duty')?.result, 57.7)
const later = structuredClone(run)
later.steps.changes_2 = structuredClone(later.steps.changes_1)
;(later.steps.changes_2 as ChangeResult).rerun[0].result = 50
assert.equal(latestInterfaces(later).find(row => row.rule === 'fault_duty')?.result, 50)
assert.equal(latestInterfaces(later, 'changes_1').find(row => row.rule === 'fault_duty')?.result, 67.8, 'A revision link selects the result at that revision')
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
console.log('T18 edge checks passed: repeated/added/removed words, refused revisions, level-only links, shared gaps, absent cells, unknown units, zero prices and skipped steps.')

