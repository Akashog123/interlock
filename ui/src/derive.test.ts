import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileName, interfaceKey, latestInterfaces, latestReview, packages, openItems, projectFinding, studyRequest, verdictCounts, signed } from './derive.ts'
import type { RunData, InterfaceResult, ChangeResult, LevelResult } from './types.ts'
import { href, parseRoute } from './router.ts'

const folder = resolve(process.env.UI_REFERENCE ?? '../../../interlock/tasks/ui_reference')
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
assert.equal(items.length, Object.values(steps).reduce((sum, step) => sum + (step.needs_human?.length ?? 0), 0) + interfaces.filter(row => row.state !== 'PASS').length + steps.dates.results.filter((row: { state: string }) => row.state !== 'on_track').length)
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

