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
  if (name === 'Needs') { assert.match(html, /Open \(7\)/); assert.match(html, /Resolved \(0\)/); assert.match(html, /Resolve…/); assert.match(html, /What to check/); assert.match(html, /Show page/) }
  if (name === 'Runs') { assert.match(html, /Run demo again/); assert.match(html, /59 of 59 text units accounted for/); assert.match(html, /check_changes/); assert.match(html, /Replayed from recorded answers/); assert.match(html, /Errors and skipped steps/); assert.match(html, /Run notes/); assert.match(html, /U040/); assert.match(html, /Guaranteed minimum impedance/); assert.doesNotMatch(html, /<details[^>]*\bopen\b/) }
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
assert.match(inbox, /Open \(6\)/)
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
assert.equal((phoneMap.match(/class="edge-button map-list-row"/g) ?? []).length, 3)
assert.doesNotMatch(phoneMap, /<svg|<path/)
globalThis.matchMedia = () => ({ matches: false })
for (const name of ['Changes', 'Bids', 'Needs', 'Runs']) {
  const Screen = (await import(`../src/${name}.tsx`)).default
  const html = renderToStaticMarkup(React.createElement(Screen, { run: { id: 'empty', steps: {}, summary: {}, reviews: [] }, retry() {}, reviewed() {}, opened() {}, query: new URLSearchParams() }))
  assert.ok(html.length > 100, `${name} keeps its empty frame`)
  assert.doesNotMatch(html, /undefined|NaN/)
}
console.log('Render checks passed: seven screens, matching decision counts (7 open / 6 after resolution), package revisions, phone map, labels, replay costs and server-only review marks.')
