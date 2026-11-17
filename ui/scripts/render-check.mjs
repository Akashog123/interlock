import assert from 'node:assert/strict'
import { readFileSync, readdirSync, existsSync } from 'node:fs'
import { resolve, dirname } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { registerHooks } from 'node:module'
import ts from 'typescript'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

// Exercise actual screen markup without a browser or a DOM testing package.
registerHooks({
  resolve(specifier, context, next) {
    if (specifier.startsWith('.') && context.parentURL && !/\.[a-z]+$/.test(specifier)) {
      const base = resolve(dirname(fileURLToPath(context.parentURL)), specifier)
      const found = ['.ts', '.tsx'].map(extension => base + extension).find(existsSync)
      if (found) return next(pathToFileURL(found).href, context)
    }
    return next(specifier, context)
  },
  load(url, context, next) {
    if (/\.tsx?$/.test(url)) return { format: 'module', shortCircuit: true, source: ts.transpileModule(readFileSync(fileURLToPath(url), 'utf8'), { compilerOptions: { module: ts.ModuleKind.ESNext, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022 } }).outputText }
    return next(url, context)
  },
})
globalThis.window = {}
globalThis.document = { createElement: () => ({ style: {} }) }
globalThis.matchMedia = () => ({ matches: false })
const folder = resolve(process.env.UI_REFERENCE ?? 'fixtures/demo_run')
const steps = Object.fromEntries(readdirSync(folder).filter(name => name.endsWith('.json') && name !== 'summary.json').map(name => [name.slice(0, -5), JSON.parse(readFileSync(resolve(folder, name), 'utf8'))]))
const run = { id: 'reference', summary: JSON.parse(readFileSync(resolve(folder, 'summary.json'), 'utf8')), steps, reviews: [] }
const { getRun } = await import('../src/api.ts')
const originalFetch = globalThis.fetch
globalThis.fetch = async () => Response.json(run)
const decoded = await getRun('reference')
globalThis.fetch = originalFetch
assert.ok(decoded.data)
assert.ok(Object.values(decoded.data.steps).every(step => Array.isArray(step) || !step.error), 'Every reference step must pass API validation')
for (const name of ['Overview', 'Interfaces', 'Compliance', 'Changes', 'Bids', 'Needs', 'Runs']) {
  const Screen = (await import(`../src/${name}.tsx`)).default
  const html = renderToStaticMarkup(React.createElement(Screen, { run: decoded.data, retry() {}, reviewed() {}, opened() {}, query: new URLSearchParams('step=submittal_ours_t1_submittal_rev1_substitution&req=R013') }))
  assert.ok(html.length > (name === 'Runs' ? 1000 : 2000), `${name} renders its real content`)
  assert.ok(!html.includes('F:\\Projects'), `${name} must not display full document paths`)
  if (name === 'Overview') assert.match(html, /59 of 59 text units accounted for/)
  if (name === 'Interfaces') { assert.match(html, /67.8/); assert.match(html, /Copy request/); assert.match(html, /Show page/) }
  if (name === 'Compliance') { assert.match(html, /Override/); assert.match(html, /Winding material/); assert.match(html, /Confidence/) }
  if (name === 'Changes') { assert.match(html, /Show unchanged \(59\)/); assert.match(html, /<del>64<\/del>/); assert.match(html, /<ins>62<\/ins>/); assert.match(html, /Date consequence/); assert.equal((html.match(/<section class="panel stack">/g) ?? []).length, 3) }
  if (name === 'Bids') { assert.match(html, /Recommend bidder A/); assert.match(html, /Export to Excel/); assert.match(html, /\/api\/runs\/reference\/report.xlsx/); assert.match(html, /35 rows hidden/); assert.match(html, /req=R011/); assert.match(html, /Show page/); assert.match(html, /Total Bid Price: USD 398,500/); assert.doesNotMatch(html, /Price quote is unverified/); assert.doesNotMatch(html, /style="width:[^\"]+%/) }
  if (name === 'Needs') { assert.match(html, /Open \(8\)/); assert.match(html, /Resolved \(0\)/); assert.match(html, /Resolve…/); assert.match(html, /What to check/); assert.match(html, /Show page/) }
  if (name === 'Runs') { assert.match(html, /Run demo again/); assert.match(html, /59 of 59 text units accounted for/); assert.match(html, /check_changes/); assert.match(html, /Replayed from recorded answers/); assert.match(html, /Errors and skipped steps/); assert.match(html, /Run notes/); assert.match(html, /U006 on page 1/); assert.match(html, /Guaranteed minimum impedance/); assert.doesNotMatch(html, /<details[^>]*\bopen\b/) }
}
const { default: Changes } = await import('../src/Changes.tsx')
const rejected = structuredClone(decoded.data)
rejected.steps.changes_0.addendum_like = true
rejected.steps.changes_0.needs_human = ['Confirm the addendum instructions.']
delete rejected.steps.changes_1
const handoff = renderToStaticMarkup(React.createElement(Changes, { run: rejected, retry() {} }))
assert.match(handoff, /Confirm the addendum instructions/)
assert.doesNotMatch(handoff, /Show unchanged|<del>|<ins>|Re-pointed/)
const { default: Needs } = await import('../src/Needs.tsx')
const { reviewItems } = await import('../src/derive.ts')
const key = reviewItems(decoded.data)[0].key
const resolved = { ...decoded.data, reviews: [{ key, decision: 'resolve', note: 'Engineer checked the source.', reviewer: 'Reviewer', time: '2026-11-18T12:00:00Z' }] }
const inbox = renderToStaticMarkup(React.createElement(Needs, { run: resolved, reviewed() {}, query: new URLSearchParams({ tab: 'resolved', item: key }) }))
assert.match(inbox, /Open \(7\)/)
assert.match(inbox, /Resolved \(1\)/)
assert.match(inbox, /Engineer checked the source/)
assert.match(inbox, /Reopen/)
const { WorkspaceNav } = await import('../src/App.tsx')
const { default: Overview } = await import('../src/Overview.tsx')
const { default: Interfaces } = await import('../src/Interfaces.tsx')
const { default: Compliance } = await import('../src/Compliance.tsx')
const { SavedRow } = await import('../src/Runs.tsx')
const render = (Component, props) => renderToStaticMarkup(React.createElement(Component, props))
for (const data of [decoded.data, resolved]) {
  const badge = render(WorkspaceNav, { run: data, runId: data.id, screen: 'needs', close() {} }).match(/class="nav-count">(\d+)</)?.[1] ?? '0'
  const open = render(Needs, { run: data, reviewed() {}, query: new URLSearchParams() }).match(/Open \((\d+)\)/)?.[1]
  const overview = render(Overview, { run: data, retry() {} })
  assert.equal(badge, open, 'Sidebar badge and Open tab use the same decision count, including resolved reviews')
  assert.ok(overview.includes(`${badge} open`), 'Overview agrees with the badge')
}
const overview = render(Overview, { run: decoded.data, retry() {} })
const packageTable = overview.match(/<table class="package-table">([\s\S]*?)<\/table>/)?.[1] ?? ''
assert.equal((packageTable.match(/class="clickable"/g) ?? []).length, 2)
assert.match(packageTable, /replaces ours_t1_submittal_rev0.pdf/)
assert.doesNotMatch(packageTable, /ours_bid_[abc]/)
assert.match(overview, /3 bids for t1 · recommend A/)
const interfaceHtml = render(Interfaces, { run: decoded.data, retry() {}, query: new URLSearchParams() })
assert.match(interfaceHtml, /class="stack interface-left">[\s\S]*All interfaces[\s\S]*<\/div>\s*<section class="panel calc-card/)
assert.ok(interfaceHtml.indexOf('All interfaces') < interfaceHtml.indexOf('Study-update request'))
assert.match(interfaceHtml, /Short-circuit rating/)
assert.doesNotMatch(interfaceHtml, /sccr_ka|impedance_pct/)
const saved = render(SavedRow, { row: { id: 'reference', updated: '2026-11-18T01:46:00' }, run: decoded.data, choose() {} })
assert.match(saved, /Interlock team synthetic electrical room/)
assert.match(saved, /18 Nov 2026, 01:46/)
assert.match(saved, /Replayed from recorded answers/)
assert.doesNotMatch(saved, /USD 0.000/)
const originalCost = render(SavedRow, { row: { id: 'reference' }, run: { ...decoded.data, summary: { ...decoded.data.summary, original_cost_usd: 1.25 } }, choose() {} })
assert.match(originalCost, /Recording: USD 1.250/)
const findingKey = 'finding:submittal_ours_t1_submittal_rev1_substitution:R013'
for (const decision of ['accept', 'override']) {
  const props = { run: { ...decoded.data, reviews: [{ key: findingKey, decision, note: 'Checked', reviewer: 'Engineer', time: '2026-11-18T12:00:00Z' }] }, query: new URLSearchParams('step=submittal_ours_t1_submittal_rev1_substitution&req=R013'), retry() {}, reviewed() {} }
  assert.match(render(Compliance, props), new RegExp(decision === 'accept' ? 'Reviewed' : 'Overridden'))
  const reloaded = render(Compliance, { ...props, run: decoded.data })
  assert.doesNotMatch(reloaded, /finding-review|Checked|Engineer/)
}
globalThis.matchMedia = () => ({ matches: true })
const { default: InterfaceMap } = await import('../src/InterfaceMap.tsx')
const { latestInterfaces } = await import('../src/derive.ts')
const phoneMap = render(InterfaceMap, { rows: latestInterfaces(decoded.data), records: Object.values(decoded.data.steps).flatMap(step => step.package ? [step.package] : []), select() {} })
assert.match(phoneMap, /t1 transformer → msb1 switchboard/)
assert.match(phoneMap, /67.8 \/ 65.*kA/)
assert.equal((phoneMap.match(/class="edge-button map-list-row"/g) ?? []).length, 4)
assert.doesNotMatch(phoneMap, /<svg|<path/)
globalThis.matchMedia = () => ({ matches: false })
for (const name of ['Changes', 'Bids', 'Needs', 'Runs']) {
  const Screen = (await import(`../src/${name}.tsx`)).default
  const html = renderToStaticMarkup(React.createElement(Screen, { run: { id: 'empty', steps: {}, summary: {}, reviews: [] }, retry() {}, reviewed() {}, opened() {}, query: new URLSearchParams() }))
  assert.ok(html.length > 100, `${name} keeps its empty frame`)
  assert.doesNotMatch(html, /undefined|NaN/)
}
console.log('Render checks passed: seven screens, matching decision counts (8 open / 7 after resolution), package revisions, phone map, labels, replay costs and server-only review marks.')

const { default: Runs } = await import('../src/Runs.tsx')
const renderRun = data => render(Runs, { run: data, retry() {}, opened() {} })
const proofHtml = renderRun(decoded.data)
const scoreTable = html => html.match(/<table aria-label="Scorecard">([\s\S]*?)<\/table>/)?.[1] ?? ''
const reliabilityTable = html => html.match(/<table aria-label="Reliability buckets">([\s\S]*?)<\/table>/)?.[1] ?? ''
assert.match(proofHtml, /<h2>Proof<\/h2>/)
assert.match(proofHtml, /469 of 469 quotes re-found on their pages/)
assert.match(proofHtml, /Every quote in this run was searched again on its cited page, without the model\./)
assert.ok(proofHtml.indexOf('aria-label="Proof"') < proofHtml.indexOf('aria-label="Per-tool usage"'), 'Proof appears above tool accounting')
assert.match(proofHtml, /Scored against ours_demo/)
assert.match(proofHtml, /Labels written by our team for our own documents; real-document labels are pending\./)
assert.match(scoreTable(proofHtml), /class="mono">A1/)
assert.match(scoreTable(proofHtml), /100%/)
assert.match(scoreTable(proofHtml), /91\.8%/)
assert.match(scoreTable(proofHtml), /precision 100% · recall 100%/)
assert.match(scoreTable(proofHtml), /469 of 469 quotes re-found/)
assert.match(scoreTable(proofHtml), /see per-tool table/)
assert.match(scoreTable(proofHtml), /A4<\/td><td[^>]*>Dangerous errors<\/td><td[^>]*>0<\/td>/, 'A4 is a count, not a percentage')
assert.doesNotMatch(scoreTable(proofHtml), /\[object Object\]|cost_usd|check_changes/)
assert.match(scoreTable(proofHtml), /class="pill ">PASS/)
assert.match(scoreTable(proofHtml), /class="pill neg">FAIL/)
assert.match(reliabilityTable(proofHtml), /Confidence band[\s\S]*Count[\s\S]*Accuracy[\s\S]*Mean confidence/)
assert.match(reliabilityTable(proofHtml), /0\.7-0\.9[\s\S]*140[\s\S]*100%[\s\S]*80%/)
assert.match(reliabilityTable(proofHtml), /0\.9-1[\s\S]*56[\s\S]*100%[\s\S]*95%/)
assert.match(reliabilityTable(proofHtml), /0-0\.5[\s\S]*>0<\/td>[\s\S]*not run/)
assert.match(overview, /Quotes re-found<\/p><p class="strip-value ">469 of 469<\/p>/)

const legacyRun = structuredClone(decoded.data)
delete legacyRun.steps.reverify
delete legacyRun.steps.scorecard
const legacyHtml = renderRun(legacyRun)
assert.match(legacyHtml, /Not re-verified: this run was saved before the check existed\./)
assert.match(legacyHtml, /No labelled set for this project: accuracy is not measured on this run\./)
assert.doesNotMatch(legacyHtml, /0 of 0|Scored against|aria-label="Scorecard"/)
assert.match(render(Overview, { run: legacyRun, retry() {} }), /Quotes re-found<\/p><p class="strip-value muted">not checked<\/p>/)
const legacySaved = render(SavedRow, { row: { id: 'reference', updated: '2026-11-18T01:46:00' }, run: legacyRun, choose() {} })
assert.equal(saved, legacySaved, 'Saved row, its six cells and its cost text are unchanged by proof files')
assert.equal((saved.match(/<td\b/g) ?? []).length, 6, 'No column added to saved runs')

const incompleteProof = structuredClone(decoded.data)
incompleteProof.steps.reverify.found = incompleteProof.steps.reverify.total - 1
incompleteProof.steps.reverify.failures = [
  { file: 'C:\\private\\ours_step.json', page: 2, reason: 'quote not found on page 2', location: '$.findings[0]' },
  { file: '/private/ours_unreadable.json', reason: 'File could not be read', location: '$' },
]
incompleteProof.steps.scorecard.synthetic = false
incompleteProof.steps.scorecard.metrics.A1 = { ...incompleteProof.steps.scorecard.metrics.A1, status: 'not run', value: null, reason: 'Labels pending' }
incompleteProof.steps.scorecard.reliability.buckets = []
const incompleteHtml = renderRun(incompleteProof)
assert.match(incompleteHtml, /class="proof-summary negative">468 of 469/)
assert.match(incompleteHtml, /Quote checks to review: <span class="negative">2<\/span>/)
assert.match(incompleteHtml, /<th>File<\/th><th class="num">Page<\/th><th>Reason<\/th>/)
assert.match(incompleteHtml, /ours_step\.json[\s\S]*data-label="Page">2[\s\S]*quote not found on page 2/)
assert.match(incompleteHtml, /ours_unreadable\.json[\s\S]*class="num missing" data-label="Page">—/)
assert.doesNotMatch(incompleteHtml, /private|Labels written by our team/)
assert.match(incompleteHtml, /Labels pending/)
assert.match(scoreTable(incompleteHtml), /class="pill muted">not run/)
assert.match(reliabilityTable(incompleteHtml), /colSpan="4" class="muted">not run/i)
assert.match(render(Overview, { run: incompleteProof, retry() {} }), /Quotes re-found<\/p><p class="strip-value negative">468 of 469/)
delete incompleteProof.steps.scorecard.reliability
assert.match(reliabilityTable(renderRun(incompleteProof)), /not run/)
incompleteProof.steps.reverify = { total: 0, found: 0, summary: '0 of 0 quotes re-found', failures: [] }
assert.match(renderRun(incompleteProof), /0 of 0 quotes re-found on their pages/)
assert.match(render(Overview, { run: incompleteProof, retry() {} }), /Quotes re-found<\/p><p class="strip-value ">0 of 0/)
for (const key of ['reverify', 'scorecard']) {
  const onlyOne = structuredClone(decoded.data)
  delete onlyOne.steps[key]
  const html = renderRun(onlyOne)
  assert.match(html, key === 'reverify' ? /Not re-verified/ : /No labelled set/)
  assert.match(html, key === 'reverify' ? /Scored against/ : /469 of 469 quotes re-found on their pages/)
}
const unreadableProof = structuredClone(decoded.data)
unreadableProof.steps.reverify = { error: 'Quote check could not be read.' }
unreadableProof.steps.scorecard = { error: 'Scorecard could not be read.' }
const unreadableHtml = renderRun(unreadableProof)
assert.match(unreadableHtml, /Quote check could not be read\./)
assert.match(unreadableHtml, /Scorecard could not be read\./)
assert.match(unreadableHtml, /Retry/)
assert.doesNotMatch(unreadableHtml, /469 of 469|0 of 0|Not re-verified|No labelled set/)
assert.match(render(Overview, { run: unreadableProof, retry() {} }), /not checked/)
console.log('T21 render checks passed: proof placement, all value formats, status tones, reliability, missing/partial/unreadable proof, overview strip and unchanged six-cell saved rows.')

// New interface names must survive transport validation and the actual screen render.
const quote = { doc: 'ours_ratings.json', page: 1, quote: 'OURS synthetic equipment ratings.', verified: true }
const newInput = (packageName, name, value, unit) => ({ package: packageName, name, value, unit, cite: quote })
const screen = { state: 'PASS', result: null, limit: null, margin_pct: null, assumptions: [], needs: [], action: '', confidence: .9 }
const newRulesRun = {
  id: 'new-rules', summary: {}, reviews: [], steps: {
    interfaces: { run: { tool: 'check_interfaces' }, error: null, study_update_request: null, results: [
      { ...screen, rule: 'generator_ats', from_package: 'generator', to_package: 'transfer', result: 5.01, limit: 42, margin_pct: 88.1, calc: 'FLA = 601.4 A; I = 5.01 kA', inputs: [newInput('generator', 'subtransient_x_pct', 12, '%'), newInput('transfer', 'ampere_a', 800, 'A'), newInput('transfer', 'wcr_ka', 42, 'kA')] },
      { ...screen, rule: 'ground_fault', from_package: 'transformer', to_package: 'board', result: 1200, limit: 1000, calc: 'Ground-fault protection provided', inputs: [newInput('transformer', 'secondary_ln_v', 277, 'V'), newInput('board', 'gfp', 1, 'bool')] },
    ] },
    submittal_transfer: { run: { tool: 'check_submittal' }, error: null, findings: [], counts: {}, needs_human: [], doc: quote.doc, package: { package: 'transfer', type: 'ats', doc: quote.doc, supplier_doc: true, values: {} } },
  },
}
globalThis.fetch = async () => Response.json(newRulesRun)
let newRules
try { newRules = (await getRun('new-rules')).data } finally { globalThis.fetch = originalFetch }
assert.ok(newRules)
assert.equal(newRules.steps.interfaces.error, null)
assert.equal(newRules.steps.interfaces.results.length, 2)
for (const [rule, connection, labels] of [
  ['generator_ats', 'generator->transfer', ['Generator to transfer switch', 'Continuous rating', 'Withstand and closing rating', 'Subtransient reactance', '5.01', 'kA']],
  ['ground_fault', 'transformer->board', ['Ground-fault protection', 'Secondary line-to-neutral voltage', '1200']],
]) {
  const html = render(Interfaces, { run: newRules, retry() {}, query: new URLSearchParams({ interface: `${rule}:${connection}` }) })
  for (const text of labels) assert.ok(html.includes(text), `${rule} renders ${text}`)
  assert.match(html, /transfer switch/)
  assert.doesNotMatch(html, /undefined|NaN/)
}
assert.match(render(Overview, { run: newRules, retry() {} }), /transfer switch/)
globalThis.matchMedia = () => ({ matches: true })
assert.match(render(InterfaceMap, { rows: latestInterfaces(newRules), records: [newRules.steps.submittal_transfer.package], select() {} }), /transfer switch/)
globalThis.matchMedia = () => ({ matches: false })
console.log('T22 checks passed: both new rules validate and render; transfer switch and all five parameter labels render.')
