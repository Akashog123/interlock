const screenFiles = {"Overview": "screens/overview.tsx", "Interfaces": "screens/interfaces.tsx", "Compliance": "screens/compliance.tsx", "Changes": "screens/changes.tsx", "Bids": "screens/bids.tsx", "Schedule": "screens/schedule.tsx", "Needs": "screens/needs.tsx", "Runs": "screens/runs.tsx"}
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
    if (/\.tsx?$/.test(url)) return {
      format: 'module', shortCircuit: true,
      source: ts.transpileModule(readFileSync(fileURLToPath(url), 'utf8'), {
        compilerOptions: { module: ts.ModuleKind.ESNext, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022 },
      }).outputText,
    }
    return next(url, context)
  },
})
// motion treats any `window` as a browser; its layout tracking needs listener methods.
globalThis.window = { addEventListener() {}, removeEventListener() {} }
globalThis.document = { createElement: () => ({ style: {} }) }
globalThis.matchMedia = () => ({ matches: false })
const folder = resolve(process.env.UI_REFERENCE ?? 'fixtures/demo_run')
const steps = Object.fromEntries(readdirSync(folder)
  .filter(name => name.endsWith('.json') && name !== 'summary.json' && name !== 'open_items.json' && name !== 'owners.json')
  .map(name => [name.slice(0, -5), JSON.parse(readFileSync(resolve(folder, name), 'utf8'))]))
// Expected values come from the recording itself: model answers vary between recordings.
const revisedFault = steps.changes_1.rerun.find(r => r.rule === 'fault_duty')
const faultNumber = String(revisedFault.result).replace('.', '\\.')
const quoteCount = `${steps.reverify.found} of ${steps.reverify.total}`
const quoteShort = `${steps.reverify.total - 1} of ${steps.reverify.total}`
const units = `${steps.extract.coverage.accounted} of ${steps.extract.coverage.units}`
const unchangedCounts = Object.entries(steps).filter(([key]) => key.startsWith('changes'))
  .map(([, step]) => (step.repointed ?? []).filter(row => row.status === 'unchanged').length)
const marginText =`${revisedFault.margin_pct < 0 ? '−' : ''}${Math.abs(revisedFault.margin_pct).toFixed(1)}%`
const run = { id: 'reference', summary: JSON.parse(readFileSync(resolve(folder, 'summary.json'), 'utf8')), steps, reviews: [] }
// The old recording predates server drafts; supply server text without rebuilding it here.
const serverDraft = 'OURS server-authored revision draft.\nThis screen is not a fault study.'
run.steps.changes_1.study_update_request = serverDraft
const { getRun } = await import('../src/api/client.ts')
const originalFetch = globalThis.fetch
globalThis.fetch = async () => Response.json(run)
const decoded = await getRun('reference')
globalThis.fetch = originalFetch
assert.ok(decoded.data)
assert.ok(Object.values(decoded.data.steps).every(step => Array.isArray(step) || !step.error),
  'Every reference step must pass API validation')
for (const name of ['Overview', 'Interfaces', 'Compliance', 'Changes', 'Bids', 'Schedule', 'Needs', 'Runs']) {
  const Screen = (await import(`../src/${screenFiles[name]}`)).default
  const html = renderToStaticMarkup(React.createElement(Screen, {
    run: decoded.data, onRetry() {}, onReviewed() {}, onOpened() {},
    query: new URLSearchParams('step=submittal_ours_t1_submittal_rev1_substitution&req=R014'),
  }))
  assert.ok(html.length > (['Runs', 'Schedule'].includes(name) ? 1000 : 2000), `${name} renders its real content`)
  assert.ok(!html.includes('F:\\Projects'), `${name} must not display full document paths`)
  assert.equal((html.match(/<h1>/g) ?? []).length, 1, `${name} owns one page heading`)
  if (name === 'Overview') {
    assert.ok(html.includes(`${units} text units accounted for`))
    assert.match(html, /award awaiting review/)
    assert.doesNotMatch(html, /award recommended: A/)
  }
  if (name === 'Interfaces') {
    assert.match(html, new RegExp(faultNumber)); assert.match(html, /Copy request/); assert.match(html, /Show page/)
    assert.match(html, /Confirm whether the fault study used these values; if not, request a study update\./)
  }
  if (name === 'Compliance') { assert.match(html, /Override/); assert.match(html, /Winding material/); assert.match(html, /Confidence/) }
  if (name === 'Changes') {
    assert.ok(unchangedCounts.some(n => html.includes(`Show unchanged (${n})`)), 'unchanged count comes from a revision')
    assert.match(html, /<del>64<\/del>/)
    assert.match(html, /<ins>62<\/ins>/)
    assert.match(html, /Date consequence/)
    assert.equal((html.match(/aria-label="Revision"/g) ?? []).length, 2)
  }
  if (name === 'Bids') {
    assert.match(html, /Needs a person/)
    assert.doesNotMatch(html, /Recommend bidder A|Recommended: Bidder/)
    assert.match(html, /not recommended yet: 2 spec item/)
    assert.match(html, /changed R012/)
    assert.match(html, /permanent oil sampling port/)
    assert.match(html, /Export to Excel/)
    assert.match(html, /\/api\/runs\/reference\/report.xlsx/)
    assert.match(html, /36 rows hidden/)
    assert.match(html, /req=R012/)
    assert.match(html, /Show page/)
    assert.match(html, /Total Bid Price: USD 412,000/)
    assert.match(html, /Bidder B: USD 398,500/)
    assert.doesNotMatch(html, /Price quote is unverified/)
    assert.doesNotMatch(html, /style="width:[^\"]+%/)
  }
  if (name === 'Schedule') {
    assert.ok(html.includes('t1: premium USD 24,000 vs liquidated damages USD 2,500/day × 15 days avoided = USD 37,500 (ours_po_excerpt.pdf p1; a person confirms the clause has no cap, condition or tier)'), 'the recovery card renders the full damages clause')
  }
  if (name === 'Needs') {
    const { openItems } = await import('../src/domain/derive.ts')
    assert.equal(openItems(decoded.data).length, 11)
    assert.ok(html.includes('Open (11)'), 'the revised demo has eleven open decisions')
    assert.match(html, /Resolved \(0\)/)
    assert.match(html, /Resolve…/)
    assert.match(html, /Why it needs a person/)
    assert.match(html, /Show page/)
  }
  if (name === 'Runs') {
    assert.match(html, /Run demo again/)
    assert.ok(html.includes(`${units} text units accounted for`))
    assert.match(html, /check_changes/)
    assert.match(html, /Replayed from recorded answers/)
    assert.match(html, /Errors and skipped steps/)
    assert.match(html, /Run notes/)
    // Extraction notes appear when the recording has any; the package note below always does.
    if (steps.extract.needs_human.length) assert.ok(html.includes(steps.extract.needs_human[0].split(":")[0]))
    assert.match(html, /Guaranteed minimum impedance/)
    assert.doesNotMatch(html, /<details[^>]*\bopen\b/)
  }
}
const { default: Changes } = await import('../src/screens/changes.tsx')
const rejected = structuredClone(decoded.data)
rejected.steps.changes_0.addendum_like = true
rejected.steps.changes_0.needs_human = ['Confirm the addendum instructions.']
delete rejected.steps.changes_1
const handoff = renderToStaticMarkup(React.createElement(Changes, { run: rejected, onRetry() {} }))
assert.match(handoff, /Confirm the addendum instructions/)
assert.doesNotMatch(handoff, /Show unchanged|<del>|<ins>|Re-pointed/)
const { default: Needs } = await import('../src/screens/needs.tsx')
const { reviewItems } = await import('../src/domain/derive.ts')
// An extraction hand-off names its document without inventing page evidence; actionable missing
// findings keep their supplier evidence and action when selected in the same screen.
const coverageRun = structuredClone(decoded.data)
coverageRun.steps.extract.needs_human = ['Confirm the scanned page coverage.']
coverageRun.steps.extract.coverage.unaccounted = ['7']
const coverageKey = `extract:${encodeURIComponent('Confirm the scanned page coverage.')}`
const coverageHtml = renderToStaticMarkup(React.createElement(Needs, {
  run: coverageRun, onReviewed() {}, query: new URLSearchParams({ item: coverageKey }),
}))
const coverageDetail = coverageHtml.match(/<section[^>]*aria-label="Selected decision"[\s\S]*/)?.[0]
assert.ok(coverageDetail, 'The requested extraction hand-off is selected')
assert.match(coverageDetail, /Confirm specification coverage/)
assert.match(coverageDetail, /ours_spec.pdf[\s\S]*Extraction/)
assert.match(coverageDetail, /No page evidence was attached to this hand-off/)
assert.doesNotMatch(coverageDetail, /page undefined|quote was not verified|Show page/)
const missingRun = structuredClone(decoded.data)
const missingFinding = missingRun.steps.submittal_ours_bid_a.findings[0]
missingFinding.verdict = 'missing'
missingFinding.evidence.value = null
missingFinding.needs = ['Request the supplier rating.']
const missingHtml = renderToStaticMarkup(React.createElement(Needs, {
  run: missingRun, onReviewed() {}, query: new URLSearchParams({ item: 'finding:submittal_ours_bid_a:R001' }),
}))
assert.match(missingHtml, /Bid A[\s\S]*Missing/)
assert.match(missingHtml, /Request the supplier rating\./)
assert.match(missingHtml, /Show page/)
assert.match(missingHtml, /Open in Compliance/)
const key = reviewItems(decoded.data)[0].key
const resolved = { ...decoded.data, reviews: [{ key, decision: 'resolve', note: 'Engineer checked the source.',
  reviewer: 'Reviewer', time: '2026-11-18T12:00:00Z' }] }
const inbox = renderToStaticMarkup(React.createElement(Needs, {
  run: resolved, onReviewed() {}, query: new URLSearchParams({ tab: 'resolved', item: key }),
}))
assert.ok(inbox.includes(`Open (${reviewItems(decoded.data).length - 1})`), 'one item moved to Resolved')
assert.match(inbox, /Resolved \(1\)/)
assert.match(inbox, /Engineer checked the source/)
assert.match(inbox, /Reopen/)
const { WorkspaceNav } = await import('../src/app/nav.tsx')
const { default: Overview } = await import('../src/screens/overview.tsx')
const { default: Interfaces } = await import('../src/screens/interfaces.tsx')
const { default: Compliance } = await import('../src/screens/compliance.tsx')
const { SavedRow } = await import('../src/screens/runs.tsx')
const render = (Component, props) => renderToStaticMarkup(React.createElement(Component, props))
for (const data of [decoded.data, resolved]) {
  const badge = render(WorkspaceNav, { run: data, runId: data.id, screen: 'needs', onClose() {} })
    .match(/data-open-count[^>]*>(\d+)</)?.[1] ?? '0'
  const open = render(Needs, { run: data, onReviewed() {}, query: new URLSearchParams() }).match(/Open \((\d+)\)/)?.[1]
  const overview = render(Overview, { run: data, onRetry() {} })
  assert.equal(badge, open, 'Sidebar badge and Open tab use the same decision count, including resolved reviews')
  assert.ok(overview.includes(`${badge} open`), 'Overview agrees with the badge')
}
const overview = render(Overview, { run: decoded.data, onRetry() {} })
const packageTable = overview.match(/<table[^>]*aria-label="Packages"[^>]*>([\s\S]*?)<\/table>/)?.[1] ?? ''
assert.equal((packageTable.match(/data-package=/g) ?? []).length, 2)
assert.match(packageTable, /replaces ours_t1_submittal_rev0.pdf/)
assert.doesNotMatch(packageTable, /ours_bid_[abc]/)
assert.match(overview, /3 bids for t1 · award needs a person/)
const interfaceHtml = render(Interfaces, { run: decoded.data, onRetry() {}, query: new URLSearchParams() })
assert.match(interfaceHtml, /data-interface-rule=[\s\S]*aria-label="Selected interface calculation"/)
assert.equal((interfaceHtml.match(/data-interface-rule=/g) ?? []).length, 4)
assert.ok(interfaceHtml.indexOf('Selected interface calculation') < interfaceHtml.indexOf('Study-update request'))
assert.match(interfaceHtml, /Short-circuit rating/)
assert.doesNotMatch(interfaceHtml, /sccr_ka|impedance_pct/)
const saved = render(SavedRow, { row: { id: 'reference', updated: '2026-11-18T01:46:00' }, run: decoded.data, onChoose() {} })
assert.match(saved, /Interlock team synthetic electrical room/)
assert.match(saved, /18 Nov 2026, 01:46/)
assert.match(saved, /Replayed from recorded answers/)
assert.doesNotMatch(saved, /USD 0.000/)
const originalCost = render(SavedRow, { row: { id: 'reference' },
  run: { ...decoded.data, summary: { ...decoded.data.summary, original_cost_usd: 1.25 } }, onChoose() {} })
assert.match(originalCost, /Recording: USD 1.250/)
const findingKey = 'finding:submittal_ours_t1_submittal_rev1_substitution:R014'
for (const decision of ['accept', 'override']) {
  const props = {
    run: { ...decoded.data, reviews: [{ key: findingKey, decision, note: 'Checked',
      reviewer: 'Engineer', time: '2026-11-18T12:00:00Z' }] },
    query: new URLSearchParams('step=submittal_ours_t1_submittal_rev1_substitution&req=R014'), onRetry() {}, onReviewed() {},
  }
  assert.match(render(Compliance, props), new RegExp(decision === 'accept' ? 'Reviewed' : 'Overridden'))
  const reloaded = render(Compliance, { ...props, run: decoded.data })
  assert.doesNotMatch(reloaded, /data-review-mark|Checked|Engineer/)
}
globalThis.matchMedia = () => ({ matches: true })
const { default: ConnectionMap } = await import('../src/components/connection-map.tsx')
const { latestInterfaces } = await import('../src/domain/derive.ts')
const phoneMap = render(ConnectionMap, { rows: latestInterfaces(decoded.data),
  records: Object.values(decoded.data.steps).flatMap(step => step.package ? [step.package] : []), onSelect() {} })
assert.match(phoneMap, /t1 transformer → msb1 switchboard/)
assert.match(phoneMap, new RegExp(`${faultNumber} / 65.*kA`))
assert.equal((phoneMap.match(/data-interface-rule=/g) ?? []).length, 4)
assert.doesNotMatch(phoneMap, /<svg|<path/)
globalThis.matchMedia = () => ({ matches: false })
for (const name of ['Overview', 'Interfaces', 'Compliance', 'Changes', 'Bids', 'Schedule', 'Needs', 'Runs']) {
  const Screen = (await import(`../src/${screenFiles[name]}`)).default
  const html = renderToStaticMarkup(React.createElement(Screen, {
    run: { id: 'empty', steps: {}, summary: {}, reviews: [] }, onRetry() {}, onReviewed() {}, onOpened() {}, query: new URLSearchParams(),
  }))
  assert.ok(html.length > 100, `${name} keeps its empty frame`)
  assert.doesNotMatch(html, /undefined|NaN/)
}
console.log('Render checks passed: eight screens, matching decision counts (11 open / 10 after resolution), ' +
  'package revisions, phone map, labels, replay costs and server-only review marks.')

const { default: Runs } = await import('../src/screens/runs.tsx')
const renderRun = data => render(Runs, { run: data, onRetry() {}, onOpened() {} })
const proofHtml = renderRun(decoded.data)
const scoreTable = html => html.match(/<table[^>]*aria-label="Scorecard"[^>]*>([\s\S]*?)<\/table>/)?.[1] ?? ''
const reliabilityTable = html => html.match(/<table[^>]*aria-label="Reliability buckets"[^>]*>([\s\S]*?)<\/table>/)?.[1] ?? ''
assert.match(proofHtml, /<h2>Proof<\/h2>/)
assert.ok(proofHtml.includes(`data-quote-audit="true" class="text-base font-semibold">${quoteCount} quotes re-found on their pages`))
assert.match(proofHtml, /Every quote in this run was searched again on its cited page, without the model\./)
assert.ok(proofHtml.indexOf('aria-label="Proof"') < proofHtml.indexOf('aria-label="Per-tool usage"'), 'Proof appears above tool accounting')
assert.match(proofHtml, /<h3 class="text-base font-semibold">Scored against ours_demo<\/h3>/)
assert.match(proofHtml, /Labels generated with our sample documents and checked by hand; real-document sets are scored separately\./)
assert.match(scoreTable(proofHtml), /class="[^"]*font-mono[^"]*">A1/)
assert.match(scoreTable(proofHtml), /100%/)
assert.ok(scoreTable(proofHtml).includes(`${Number((steps.scorecard.metrics.A2.value * 100).toFixed(2))}%`), 'A2 shown as recorded')
assert.match(scoreTable(proofHtml), /precision 100% · recall 100%/)
assert.ok(scoreTable(proofHtml).includes(`${quoteCount} quotes re-found`))
assert.match(scoreTable(proofHtml), /see per-tool table/)
assert.match(scoreTable(proofHtml), /A4<\/td><td[^>]*>Dangerous errors<\/td><td[^>]*>0<\/td>/, 'A4 is a count, not a percentage')
assert.doesNotMatch(scoreTable(proofHtml), /\[object Object\]|cost_usd|check_changes/)
assert.match(scoreTable(proofHtml), /bg-pill-neutral[^>]*data-score-status="PASS">PASS/)
// The demo set is synthetic, so T2 is shown but not scored, with the reason under its name.
assert.match(scoreTable(proofHtml), /Confidence reliability<p[^>]*>synthetic set: calibration is scored on real labels only<\/p>/)
assert.match(scoreTable(proofHtml), /data-score-status="not run"[^>]*>not run/)
const failedRun = structuredClone(decoded.data)
failedRun.steps.scorecard.metrics.A3.status = 'FAIL'
assert.match(scoreTable(renderRun(failedRun)), /bg-pill-negative[^>]*data-score-status="FAIL">FAIL/, 'a failed row is shown as negative')
assert.match(reliabilityTable(proofHtml), /Confidence band[\s\S]*Count[\s\S]*Accuracy[\s\S]*Mean confidence/)
assert.match(reliabilityTable(proofHtml), /0\.7-0\.9[\s\S]*140[\s\S]*100%[\s\S]*70%/)
assert.match(reliabilityTable(proofHtml), /0\.9-1[\s\S]*56[\s\S]*100%[\s\S]*93\.48%/)
assert.match(reliabilityTable(proofHtml), /0-0\.5[\s\S]*>0<\/td>[\s\S]*not run/)
assert.ok(overview.includes(`Quotes re-found</p><div><p class="">${quoteCount}</p>`))

const legacyRun = structuredClone(decoded.data)
delete legacyRun.steps.reverify
delete legacyRun.steps.scorecard
const legacyHtml = renderRun(legacyRun)
assert.match(legacyHtml, /Not re-verified: this run was saved before the check existed\./)
assert.match(legacyHtml, /No labelled set for this project: accuracy is not measured on this run\./)
assert.doesNotMatch(legacyHtml, /0 of 0|Scored against|aria-label="Scorecard"/)
assert.match(render(Overview, { run: legacyRun, onRetry() {} }), /Quotes re-found<\/p><div><p class="text-muted-foreground">not checked<\/p>/)
const legacySaved = render(SavedRow, { row: { id: 'reference', updated: '2026-11-18T01:46:00' }, run: legacyRun, onChoose() {} })
assert.equal(saved, legacySaved, 'Saved row, its six cells and its cost text are unchanged by proof files')
assert.equal((saved.match(/<td\b/g) ?? []).length, 6, 'No column added to saved runs')

const incompleteProof = structuredClone(decoded.data)
incompleteProof.steps.reverify.found = incompleteProof.steps.reverify.total - 1
incompleteProof.steps.reverify.failures = [
  { file: 'C:\\private\\ours_step.json', page: 2, reason: 'quote not found on page 2', location: '$.findings[0]' },
  { file: '/private/ours_unreadable.json', reason: 'File could not be read', location: '$' },
]
incompleteProof.steps.scorecard.synthetic = false
incompleteProof.steps.scorecard.metrics.A1 = {
  ...incompleteProof.steps.scorecard.metrics.A1, status: 'not run', value: null, reason: 'Labels pending',
}
incompleteProof.steps.scorecard.reliability.buckets = []
const incompleteHtml = renderRun(incompleteProof)
assert.ok(incompleteHtml.includes(`data-quote-audit="true" class="text-base font-semibold text-negative">${quoteShort}`))
assert.match(incompleteHtml, /Quote checks to review: <span class="text-negative">2<\/span>/)
assert.match(incompleteHtml, /<th[^>]*>File<\/th><th[^>]*text-right[^>]*>Page<\/th><th[^>]*>Reason<\/th>/)
assert.match(incompleteHtml, /ours_step\.json[\s\S]*data-label="Page">2[\s\S]*quote not found on page 2/)
assert.match(incompleteHtml, /ours_unreadable\.json[\s\S]*class="[^"]*text-right text-muted-foreground" data-label="Page">—/)
assert.doesNotMatch(incompleteHtml, /private|Labels generated with our sample documents/)
assert.match(incompleteHtml, /Labels pending/)
assert.match(scoreTable(incompleteHtml), /data-score-status="not run" class="text-muted-foreground">not run/)
assert.match(reliabilityTable(incompleteHtml), /class="[^"]*text-muted-foreground" colSpan="4">not run/i)
assert.ok(render(Overview, { run: incompleteProof, onRetry() {} }).includes(`Quotes re-found</p><div><p class="text-negative">${quoteShort}`))
delete incompleteProof.steps.scorecard.reliability
assert.match(reliabilityTable(renderRun(incompleteProof)), /not run/)
incompleteProof.steps.reverify = { total: 0, found: 0, summary: '0 of 0 quotes re-found', failures: [] }
assert.match(renderRun(incompleteProof), /0 of 0 quotes re-found on their pages/)
assert.match(render(Overview, { run: incompleteProof, onRetry() {} }), /Quotes re-found<\/p><div><p class="">0 of 0/)
for (const key of ['reverify', 'scorecard']) {
  const onlyOne = structuredClone(decoded.data)
  delete onlyOne.steps[key]
  const html = renderRun(onlyOne)
  assert.match(html, key === 'reverify' ? /Not re-verified/ : /No labelled set/)
  assert.ok(key === 'reverify' ? /Scored against/.test(html) : html.includes(`${quoteCount} quotes re-found on their pages`))
}
const unreadableProof = structuredClone(decoded.data)
unreadableProof.steps.reverify = { error: 'Quote check could not be read.' }
unreadableProof.steps.scorecard = { error: 'Scorecard could not be read.' }
const unreadableHtml = renderRun(unreadableProof)
assert.match(unreadableHtml, /Quote check could not be read\./)
assert.match(unreadableHtml, /Scorecard could not be read\./)
assert.match(unreadableHtml, /Retry/)
assert.doesNotMatch(unreadableHtml, new RegExp(`${quoteCount}|0 of 0|Not re-verified|No labelled set`))
assert.match(render(Overview, { run: unreadableProof, onRetry() {} }), /not checked/)
console.log('Render checks passed: proof placement, all value formats, status tones, reliability, ' +
  'missing/partial/unreadable proof, overview strip and unchanged six-cell saved rows.')

// New interface names must survive transport validation and the actual screen render.
const quote = { doc: 'ours_ratings.json', page: 1, quote: 'OURS synthetic equipment ratings.', verified: true }
const newInput = (packageName, name, value, unit) => ({ package: packageName, name, value, unit, cite: quote })
const screen = { state: 'PASS', result: null, limit: null, margin_pct: null, assumptions: [], needs: [], action: '', confidence: .9 }
const newRulesRun = {
  id: 'new-rules', summary: {}, reviews: [], steps: {
    interfaces: { run: { tool: 'check_interfaces' }, error: null, study_update_request: null, results: [
      { ...screen, rule: 'generator_ats', from_package: 'generator', to_package: 'transfer', result: 5.01, limit: 42, margin_pct: 88.1,
        calc: 'FLA = 601.4 A; I = 5.01 kA', inputs: [newInput('generator', 'subtransient_x_pct', 12, '%'),
          newInput('transfer', 'ampere_a', 800, 'A'), newInput('transfer', 'wcr_ka', 42, 'kA')] },
      { ...screen, rule: 'ground_fault', from_package: 'transformer', to_package: 'board', result: 1200, limit: 1000,
        calc: 'Ground-fault protection provided', inputs: [newInput('transformer', 'secondary_ln_v', 277, 'V'),
          newInput('board', 'gfp', 1, 'bool')] },
    ] },
    submittal_transfer: { run: { tool: 'check_submittal' }, error: null, findings: [], counts: {}, needs_human: [], doc: quote.doc,
      package: { package: 'transfer', type: 'ats', doc: quote.doc, supplier_doc: true, values: {} } },
  },
}
globalThis.fetch = async () => Response.json(newRulesRun)
let newRules
try { newRules = (await getRun('new-rules')).data } finally { globalThis.fetch = originalFetch }
assert.ok(newRules)
assert.equal(newRules.steps.interfaces.error, null)
assert.equal(newRules.steps.interfaces.results.length, 2)
for (const [rule, connection, labels] of [
  ['generator_ats', 'generator->transfer', ['Generator to transfer switch', 'Continuous rating', 'Withstand and closing rating',
    'Subtransient reactance', '5.01', 'kA']],
  ['ground_fault', 'transformer->board', ['Ground-fault protection', 'Secondary line-to-neutral voltage', '1,200']],
]) {
  const html = render(Interfaces, { run: newRules, onRetry() {}, query: new URLSearchParams({ interface: `${rule}:${connection}` }) })
  for (const text of labels) assert.ok(html.includes(text), `${rule} renders ${text}`)
  assert.match(html, /transfer switch/)
  assert.doesNotMatch(html, /undefined|NaN/)
}
assert.match(render(Overview, { run: newRules, onRetry() {} }), /transfer switch/)
globalThis.matchMedia = () => ({ matches: true })
assert.match(render(ConnectionMap, { rows: latestInterfaces(newRules),
  records: [newRules.steps.submittal_transfer.package], onSelect() {} }), /transfer switch/)
globalThis.matchMedia = () => ({ matches: false })
console.log('Checks passed: both new rules validate and render; transfer switch and all five parameter labels render.')

// One CSS-responsive DOM, one package pair, and all four selectable rules.
const mapRows = latestInterfaces(decoded.data)
const records = Object.values(decoded.data.steps).flatMap(step => step.package ? [step.package] : [])
const mapProps = { rows: mapRows, records, selected: 'fault_duty:t1->msb1', onSelect() {} }
const map = render(ConnectionMap, mapProps)
assert.equal((map.match(/data-connection=/g) ?? []).length, 1)
assert.equal((map.match(/data-interface-rule=/g) ?? []).length, 4)
assert.equal((map.match(/aria-pressed="true"/g) ?? []).length, 1)
assert.match(map, /no numeric limit/)
// Ground fault now PASSes, so no reference screen is INDETERMINATE (voltage and ground fault PASS with no
// numeric result). "inputs missing" labels only an INDETERMINATE screen with no result, so it must not appear.
assert.doesNotMatch(map, /inputs missing/)
assert.match(map, /4,000 \/ 5,000/)
assert.match(map, /Screened value/)
assert.match(map, /90% PASS line/)
assert.match(map, /What the states mean/)
assert.match(map, /re-run after ours_t1_submittal_rev1_substitution.pdf/)
assert.match(map, /unchanged after revision/)
const compactMap = render(ConnectionMap, { ...mapProps, compact: true })
assert.doesNotMatch(compactMap, /re-run after|unchanged after revision/)
assert.equal((compactMap.match(/data-interface-rule=/g) ?? []).length, 4)
globalThis.matchMedia = () => ({ matches: true })
assert.equal(render(ConnectionMap, mapProps), map, 'Phone and desktop use the same DOM; CSS changes the layout')
globalThis.matchMedia = () => ({ matches: false })
const pairs = render(ConnectionMap, { ...mapProps, rows: [
  ...mapRows,
  { ...mapRows[0], from_package: 'ours_source', to_package: 'ours_target' },
  { ...mapRows[0], from_package: 'msb1', to_package: 't1' },
] })
assert.equal((pairs.match(/data-connection=/g) ?? []).length, 3, 'Direction is part of the pair identity')
assert.equal((pairs.match(/data-interface-rule=/g) ?? []).length, 6)
assert.match(pairs, /Type not supplied/)
assert.doesNotMatch(pairs, /undefined|NaN|<svg|<path/)

const selectedHtml = render(Interfaces, {
  run: decoded.data, onRetry() {}, query: new URLSearchParams({ interface: 'fault_duty:t1->msb1' }),
})
assert.match(selectedHtml, /data-back[^>]*[\s\S]*Back to interfaces/)
assert.match(selectedHtml, new RegExp(`Result / limit[\\s\\S]*${faultNumber} / 65 kA[\\s\\S]*Margin[\\s\\S]*${marginText}`))
assert.match(selectedHtml, /How it was calculated/)
assert.doesNotMatch(selectedHtml, /All interfaces|<table/)
const revisionHtml = render(Interfaces, {
  run: decoded.data, onRetry() {}, query: new URLSearchParams({ revision: 'changes_0', interface: 'fault_duty:t1->msb1' }),
})
assert.match(revisionHtml, /Return to latest screenings/)
assert.match(revisionHtml, /57.7 \/ 65 kA/)
assert.doesNotMatch(revisionHtml, /Copy request/)
const unverifiedRun = structuredClone(decoded.data)
unverifiedRun.steps.interfaces.results[0].inputs[0].cite = {
  doc: 'C:\\private\\ours_unverified.pdf', page: 2, quote: 'OURS hidden quote 9999', verified: false,
}
unverifiedRun.steps.interfaces.results[0].inputs[0].value = 9999
delete unverifiedRun.steps.changes
delete unverifiedRun.steps.changes_0
delete unverifiedRun.steps.changes_1
delete unverifiedRun.steps.interfaces_current  // a run with no revision has no re-screened set
const unverifiedHtml = render(Interfaces, {
  run: unverifiedRun, onRetry() {}, query: new URLSearchParams({ interface: 'fault_duty:t1->msb1' }),
})
assert.match(unverifiedHtml, /Needs a person/)
assert.match(unverifiedHtml, /inputs missing/)
assert.doesNotMatch(unverifiedHtml, /9999|OURS hidden quote|C:\\private|57.7 \/ 65/)
for (const Component of [Overview, Interfaces]) {
  const empty = render(Component, { run: { id: 'empty', summary: {}, steps: {}, reviews: [] }, onRetry() {},
    query: new URLSearchParams() })
  assert.equal((empty.match(/<h1>/g) ?? []).length, 1)
  assert.doesNotMatch(empty, /undefined|NaN/)
  const brokenRun = structuredClone(decoded.data)
  brokenRun.steps.interfaces = { error: 'Screening is unavailable.' }
  const broken = render(Component, { run: brokenRun, onRetry() {}, query: new URLSearchParams() })
  assert.match(broken, /Screening is unavailable/)
  assert.match(broken, /Retry/)
}
assert.match(overview, /title="Needs a person">Needs person/)
assert.equal((overview.match(/<h1>/g) ?? []).length, 1)
console.log('Render checks passed: grouped directions, CSS map, selection, compact notes, revisions and evidence gates.')

// The shell owns one theme state; controlled Radix triggers keep dialog focus restoration.
const { default: App } = await import('../src/app/app.tsx')
const { ShowPage } = await import('../src/components/evidence.tsx')
globalThis.window.location = { hash: '#/runs/reference/overview' }
const shell = render(App, {})
assert.match(shell, /aria-label="Open navigation"[^>]*aria-haspopup="dialog"/)
assert.match(shell, /h-12[\s\S]*Menu/)
// Expanded by default at 232px; the column reads --sidebar so the rail can collapse it.
assert.match(shell, /style="--sidebar:232px"[^>]*grid-cols-\[var\(--sidebar\)_minmax\(0,1fr\)\]/)
assert.equal((shell.match(/<h1>/g) ?? []).length, 1)
assert.match(shell, /Switch to dark theme/)
assert.match(shell, /<main[^>]*>[\s\S]*aria-label="Loading"/)
globalThis.matchMedia = () => ({ matches: true })
assert.match(render(App, {}), /Switch to light theme/)
globalThis.matchMedia = () => ({ matches: false })
assert.match(render(ShowPage, { cite: quote }), /aria-haspopup="dialog"/)
console.log('Shell checks passed: page heading, loading card, menu/page triggers and OS theme defaults.')

// The port keeps evidence gates, route selections and clear action placement.
const complianceProps = { run: decoded.data, onRetry() {}, onReviewed() {}, query: new URLSearchParams({
  step: 'submittal_ours_t1_submittal_rev1_substitution', req: 'R014',
}) }
const compliance = render(Compliance, complianceProps)
assert.match(compliance, /<label[^>]*for="supplier-document"[^>]*>Supplier document/)
assert.match(compliance, /<select[^>]*id="supplier-document"/)
assert.match(compliance, /<option[^>]*selected=""[^>]*>t1 · ours_t1_submittal_rev1_substitution.pdf/)
assert.ok(compliance.indexOf('aria-label="Selected finding"') < compliance.indexOf('<h2>Specification'))
assert.match(compliance, /@container/)
assert.match(compliance, /@min-\[700px\]:grid-cols-2/)
assert.match(compliance, /What the states mean/)
assert.match(compliance, /aria-haspopup="dialog"[\s\S]*Override…/)
const filtered = render(Compliance, { ...complianceProps,
  query: new URLSearchParams({ step: 'submittal_ours_t1_submittal_rev1_substitution', verdict: 'deviates' }),
})
assert.equal((filtered.match(/role="option"/g) ?? []).length, 1)
assert.equal((filtered.match(/aria-pressed="true"/g) ?? []).length, 1)
assert.match(filtered, /Show all/)
// CF7: problems first; compliant rows fold behind a toggle unless one is selected.
{
  const step = 'submittal_ours_t1_submittal_rev1_substitution'
  const all = decoded.data.steps[step].findings
  const complying = all.filter(f => f.verdict === 'complies').length
  const plain = render(Compliance, { ...complianceProps, query: new URLSearchParams({ step }) })
  const ids = [...plain.matchAll(/role="option"[^>]*>[\s\S]*?font-mono[^>]*>(R\d+)</g)].map(m => m[1])
  assert.equal(ids[0], all.find(f => f.verdict === 'deviates').requirement_id, 'first row is the deviation')
  assert.equal(ids.length, all.length - complying, 'complies rows are folded')
  assert.match(plain, new RegExp(`Show ${complying} that comply`))
  const compliant = all.find(f => f.verdict === 'complies').requirement_id
  const opened = render(Compliance, { ...complianceProps, query: new URLSearchParams({ step, req: compliant }) })
  assert.equal((opened.match(/role="option"/g) ?? []).length, all.length, 'a selected compliant row unfolds the list')
  assert.doesNotMatch(opened, /that comply/)
}
const absentRequirement = structuredClone(decoded.data)
delete absentRequirement.steps.extract
assert.match(render(Compliance, { ...complianceProps, run: absentRequirement }), /source requirement is missing/)
const noSupplier = structuredClone(decoded.data)
const noEvidence = noSupplier.steps.submittal_ours_t1_submittal_rev1_substitution.findings.find(f => f.requirement_id === 'R014')
noEvidence.verdict = 'missing'
noEvidence.evidence = null
const missingSupplier = render(Compliance, { ...complianceProps, run: noSupplier })
assert.match(missingSupplier, /Not found in ours_t1_submittal_rev1_substitution.pdf; confirm it is not in another volume/)
const hiddenEvidence = structuredClone(decoded.data)
const hiddenFinding = hiddenEvidence.steps.submittal_ours_t1_submittal_rev1_substitution.findings.find(f => f.requirement_id === 'R014')
hiddenFinding.evidence = { doc: 'private/ours_hidden.pdf', page: 1, quote: 'OURS hidden supplier quote', verified: false }
hiddenEvidence.steps.extract.requirements.find(r => r.id === 'R014').verified = false
const gated = render(Compliance, { ...complianceProps, run: hiddenEvidence })
assert.match(gated, /quote was not verified/)
assert.doesNotMatch(gated, /OURS hidden supplier quote|private\//)

const repeatNeeds = structuredClone(decoded.data)
const originalItem = reviewItems(repeatNeeds)[0]
const queueProps = { run: repeatNeeds, onReviewed() {}, query: new URLSearchParams({ item: originalItem.key }) }
const decisionHtml = render(Needs, queueProps)
const detailHtml = decisionHtml.slice(decisionHtml.indexOf('aria-label="Selected decision"'))
const needs = originalItem.needs.filter(text => text.trim() !== originalItem.reason.trim())
assert.equal(detailHtml.includes('<h3>What to check</h3>'), needs.length > 0)
const reasonParagraph = renderToStaticMarkup(React.createElement('p', null, originalItem.reason))
assert.equal(detailHtml.split(reasonParagraph).length - 1, 1)
assert.match(detailHtml, /Why it needs a person/)
assert.match(detailHtml, /bg-primary[\s\S]*aria-haspopup="dialog"[\s\S]*Resolve…/)
assert.match(detailHtml, /Open in Interfaces/)
assert.match(inbox, /Reviewer[\s\S]*Engineer checked the source[\s\S]*Reopen/)
const duplicateItem = reviewItems(decoded.data).find(item => item.needs.every(text => text === item.reason))
assert.ok(duplicateItem, 'The reference run exercises a checklist that only repeats the reason')
const duplicateHtml = render(Needs, { run: decoded.data, onReviewed() {},
  query: new URLSearchParams({ item: duplicateItem.key }) })
const duplicateDetail = duplicateHtml.slice(duplicateHtml.indexOf('aria-label="Selected decision"'))
assert.doesNotMatch(duplicateDetail, /<h3>What to check<\/h3>/)
assert.match(duplicateDetail, /Why it needs a person/)
const distinctItem = reviewItems(decoded.data).find(item => item.needs.some(text => text !== item.reason))
assert.ok(distinctItem, 'The reference run also has a distinct checklist')
const distinctHtml = render(Needs, { run: decoded.data, onReviewed() {},
  query: new URLSearchParams({ item: distinctItem.key }) })
assert.match(distinctHtml, /<h3>What to check<\/h3>/)

const manyChanges = structuredClone(decoded.data)
delete manyChanges.steps.changes_1
manyChanges.steps.changes_0.changes = Array.from({ length: 7 }, (_, i) => ({
  ...manyChanges.steps.changes_0.changes[0],
  old: { page: 1, text: `OURS old clause ${i}` }, new: { page: 2, text: `OURS new clause ${i}` },
}))
const capped = render(Changes, { run: manyChanges, onRetry() {} })
assert.match(capped, /View all 7 changes/)
assert.equal((capped.match(/page 1 → 2/g) ?? []).length, 6)
assert.match(capped, />Value · requirement<\/span>/)
assert.match(capped, /Order between/)
const unrelated = structuredClone(rejected)
unrelated.steps.changes_0.addendum_like = false
unrelated.steps.changes_0.same_document = false
assert.doesNotMatch(render(Changes, { run: unrelated, onRetry() {} }), /Re-pointed|<del>|<ins>/)
const statusRun = structuredClone(manyChanges)
statusRun.steps.changes_0.repointed = ['stale', 'removed', 'moved', 'unchanged'].map((status, i) => ({
  id: `OURS-${i}`, status, old_page: 1, new_page: status === 'removed' ? null : 2,
}))
const repointHtml = render(Changes, { run: statusRun, onRetry() {} })
assert.match(repointHtml, /bg-pill-warning[^>]*>stale/)
assert.match(repointHtml, /bg-pill-negative[^>]*>removed/)
assert.match(repointHtml, />moved</)
assert.match(repointHtml, /Show unchanged \(1\)/)
assert.doesNotMatch(repointHtml, /OURS-3/)
assert.match(render(Changes, { run: decoded.data, onRetry() {} }), /href="#[^"]*interfaces\?revision=changes_1[^"]*"/)

const { default: Bids } = await import('../src/screens/bids.tsx')
const bidsHtml = render(Bids, { run: decoded.data, onRetry() {} })
const matrixHtml = bidsHtml.match(/<table[^>]*aria-label="Leveling matrix"[^>]*>([\s\S]*?)<\/table>/)?.[1] ?? ''
assert.ok(matrixHtml.indexOf('Requirement') < matrixHtml.indexOf('Bidder A'))
assert.ok(matrixHtml.indexOf('Bidder C') < matrixHtml.indexOf('Shared gap'))
assert.equal((bidsHtml.match(/Sources for USD/g) ?? []).length, 1)
assert.match(bidsHtml, /aria-label="Price comparison: Bidder B: USD 398,500; Bidder C: USD 405,000; Bidder A: USD 412,000"/)
const shared = structuredClone(decoded.data)
shared.steps.level.rows[0].shared_gap = true
assert.match(render(Bids, { run: shared, onRetry() {} }), /bg-pill-warning[^>]*>No bidder meets this/)
shared.steps.level.award.state = 'needs_human'
shared.steps.level.award.open_items = ['OURS qualification needs review']
assert.match(render(Bids, { run: shared, onRetry() {} }), /Open items[\s\S]*OURS qualification needs review/)
assert.doesNotMatch(render(Bids, { run: shared, onRetry() {} }), /Questions for the suppliers/)
shared.steps.level.award.questions = ['Please confirm a firm price for witness testing, excluded at bid.pdf p3: "Witness testing excluded"']
assert.match(render(Bids, { run: shared, onRetry() {} }), /Questions for the suppliers[\s\S]*Please confirm a firm price for witness testing/)
assert.equal((await import('../src/api/validate.ts')).validStep('level', { ...shared.steps.level, award: { ...shared.steps.level.award, questions: [1] } }), false)
delete shared.steps.level.award.questions
shared.steps.bids[0].price.cite.verified = false
shared.steps.bids[0].price.value = 999999
assert.match(render(Bids, { run: shared, onRetry() {} }), /Price quote is unverified/)
assert.doesNotMatch(render(Bids, { run: shared, onRetry() {} }), /999,999/)

for (const value of [0, 1]) {
  const booleanRun = structuredClone(newRules)
  booleanRun.steps.interfaces.results.find(row => row.rule === 'ground_fault').inputs[1].value = value
  const html = render(Interfaces, { run: booleanRun, onRetry() {},
    query: new URLSearchParams({ interface: 'ground_fault:transformer->board' }) })
  assert.match(html, new RegExp(`class="text-right">${value === 0 ? 'No' : 'Yes'}<`))
  assert.doesNotMatch(html, />[01] bool</)
}
assert.match(interfaceHtml, /1 of 4 interface screenings needs an engineer&#x27;s review/)
const { RunSwitcher } = await import('../src/app/nav.tsx')
const longProject = 'OURS long project name that does not fit within the sidebar'
const switcher = render(RunSwitcher, { selected: 'ours-selected', created: null, onClose() {}, resource: {
  result: { data: [{ id: 'ours-selected', project: longProject, updated: '2026-11-18T14:02:00' }] }, retry() {},
} })
assert.match(switcher, new RegExp(`title="${longProject} · 18 Nov 2026, 14:02"`))
assert.match(switcher, new RegExp(`>${longProject} · 18 Nov 2026, 14:02</`))
const createdSwitcher = render(RunSwitcher, { selected: 'ours-created', created: { id: 'ours-created', project: longProject },
  onClose() {}, resource: { result: { data: [] }, retry() {} } })
assert.match(createdSwitcher, new RegExp(`title="${longProject}"`))
console.log('Render checks passed: selectors, evidence order, filters, evidence gates, ' +
  'queue actions, change cap, bid sources and boolean inputs.')

// The request is server text, confidence is visible, and an unset price is not free.
assert.ok(interfaceHtml.includes(serverDraft))
const legacyDraft = structuredClone(decoded.data)
delete legacyDraft.steps.changes_1.study_update_request
assert.doesNotMatch(render(Interfaces, { run: legacyDraft, onRetry() {}, query: new URLSearchParams() }), /Copy request/)
const earlierDraft = structuredClone(decoded.data)
earlierDraft.steps.changes_0.study_update_request = 'OURS earlier server draft'
earlierDraft.steps.interfaces.results[0].state = 'INVESTIGATE'
const earlierHtml = render(Interfaces, { run: earlierDraft, onRetry() {}, query: new URLSearchParams({ revision: 'changes_0' }) })
assert.match(earlierHtml, /OURS earlier server draft/)
assert.doesNotMatch(earlierHtml, /OURS server-authored revision draft/)

const disclosed = structuredClone(decoded.data)
disclosed.steps.extract.requirements.forEach(requirement => { requirement.confidence = .8123 })
disclosed.steps.changes_0.changes.forEach(change => { change.confidence = .9123 })
disclosed.steps.extract.run.cost_known = false
assert.match(render(Overview, { run: disclosed, onRetry() {} }), /unknown \(price not set\)/)
assert.match(renderRun(disclosed), /unknown \(price not set\)/)
assert.match(render(SavedRow, { row: { id: 'reference' }, run: disclosed, onChoose() {} }), /unknown \(price not set\)/)
assert.match(render(Compliance, { ...complianceProps, run: disclosed }), /Specification[\s\S]*Confidence 0\.8123/)
assert.match(render(Bids, { run: disclosed, onRetry() {} }), /Confidence 0\.8123/)
assert.match(render(Changes, { run: disclosed, onRetry() {} }), /Confidence 0\.9123/)
disclosed.steps.extract.requirements.forEach(requirement => { requirement.confidence = 0 })
assert.match(render(Compliance, { ...complianceProps, run: disclosed }), /Confidence 0</)
disclosed.steps.extract.requirements.forEach(requirement => { requirement.confidence = null })
assert.match(render(Compliance, { ...complianceProps, run: disclosed }), /Confidence not recorded/)
console.log('Render checks passed: server drafts, revision selection, confidence and unknown prices.')

// Synthetic fields cover cases the tracked recording does not contain.
const Schedule = (await import('../src/screens/schedule.tsx')).default
const scheduled = structuredClone(decoded.data)
const deliveryRow = (item, state, rank) => ({
  item, state, rank, action: `Submit ${item} for approval today.`,
  order_by_earliest: '2026-11-01', order_by_latest: '2026-12-01',
  submit_by: '2026-11-05', approve_by: '2026-12-05', cycles: 2,
  spare_days_min: state === 'on_track' ? 5 : -10, spare_days_max: state === 'past_order_by' ? -1 : 20,
  drivers: ['Manufacture: 140 days', 'Review: 28 days'],
  calc: 'required on site: 2027-06-01; calendar days, no holidays',
})
scheduled.steps.dates.results = [deliveryRow('Later item', 'at_risk', 3), deliveryRow('Urgent item', 'past_order_by', 1), deliveryRow('Ready item', 'on_track', 2)]
const scheduleHtml = render(Schedule, { run: scheduled, onRetry() {} })
assert.ok(scheduleHtml.indexOf('Urgent item') < scheduleHtml.indexOf('Ready item'))
assert.ok(scheduleHtml.indexOf('Ready item') < scheduleHtml.indexOf('Later item'))
for (const value of ['Submit Urgent item for approval today.', 'Submit by', '2026-11-05', 'Approve by', '2026-12-05', 'Required on site', '2027-06-01', 'Review cycles', 'Manufacture: 140 days', 'Review: 28 days', 'On track', 'At risk', 'Past order-by']) assert.ok(scheduleHtml.includes(value), value)
const scheduleOverview = render(Overview, { run: { ...scheduled, steps: { dates: scheduled.steps.dates } }, onRetry() {} })
assert.ok(scheduleOverview.indexOf('Submit Urgent item') < scheduleOverview.indexOf('Submit Later item'), 'Overview lists dates by urgency rank, like the backend queue')
assert.match(scheduleOverview, /reference\/schedule/)
const navHtml = render(WorkspaceNav, { run: scheduled, runId: scheduled.id, screen: 'schedule', onClose() {} })
assert.ok(navHtml.indexOf('/bids') < navHtml.indexOf('/schedule') && navHtml.indexOf('/schedule') < navHtml.indexOf('/needs'))
assert.match(navHtml, /schedule"[^>]*aria-current="page"/)
assert.match(render(Schedule, { run: { ...scheduled, steps: {} }, onRetry() {} }), /No delivery dates in this run\./)
// A run recorded before the time chain: strip the newer date fields from the reference rows.
const oldDates = structuredClone(decoded.data)
for (const row of oldDates.steps.dates.results) for (const key of ['approve_by', 'submit_by', 'cycles', 'drivers', 'action', 'rank']) delete row[key]
const oldDateHtml = render(Schedule, { run: oldDates, onRetry() {} })
assert.match(oldDateHtml, /not computed/)
assert.match(oldDateHtml, /Required on site/)
const scheduleError = structuredClone(scheduled)
scheduleError.steps.dates.error = 'OURS schedule unavailable'
assert.match(render(Schedule, { run: scheduleError, onRetry() {} }), /OURS schedule unavailable/)

const linkedFinding = scheduled.steps.level.rows.flatMap(row => row.cells).find(cell => cell.finding.verdict !== 'complies')
scheduled.steps.dates.results[0].drivers.push(`Open ${linkedFinding.finding.requirement_id}: review needed`)
assert.match(render(Schedule, { run: scheduled, onRetry() {} }), new RegExp(`compliance\\?[^" ]*req=${linkedFinding.finding.requirement_id}`))
const bidders = scheduled.steps.bids.slice(0, 2)
scheduled.steps.level.delivery = bidders.map((bid, i) => deliveryRow(bid.bidder, i ? 'on_track' : 'past_order_by', i + 1))
for (const bid of bidders) bid.lead_time = { weeks_min: 18, weeks_max: 20, basis: 'approval', cite: { ...bid.price.cite, quote: 'OURS lead time: 18 to 20 weeks from approval.' } }
scheduled.steps.level.award = { state: 'needs_human', bidder: null, reasons: ['Choose price against delivery.'], open_items: ['Confirm the delivery premium.'], confidence: .95 }
const deliveryHtml = render(Bids, { run: scheduled, onRetry() {} })
assert.match(deliveryHtml, />Delivery</)
assert.match(deliveryHtml, /18 to 20 weeks · approval basis/)
assert.match(deliveryHtml, /Price and delivery options/)
assert.match(deliveryHtml, /Past order-by/)
assert.match(deliveryHtml, /On track/)
assert.match(deliveryHtml, /spare days/)
assert.match(deliveryHtml, /page 1/)
const leadReasonRun = structuredClone(decoded.data)
const leadCite = leadReasonRun.steps.bids[0].lead_time.cite
leadReasonRun.steps.level.award = { state: 'recommend', bidder: 'A', confidence: .95, open_items: [],
  reasons: [`A delivery on track (${leadCite.doc.split(/[\\/]/).pop()} p${leadCite.page}: "${leadCite.quote}")`] }
const leadAwardHtml = render(Bids, { run: leadReasonRun, onRetry() {} }).match(/<section[\s\S]*?<\/section>/)[0]
assert.ok(leadAwardHtml.includes(leadCite.quote), 'Award delivery reason renders its recorded lead-time quote')
assert.match(leadAwardHtml, /<blockquote[\s\S]*Show page/)
assert.doesNotMatch(leadAwardHtml, /quote was not verified/)
// A run recorded before lead times: no lead time on any bid and no delivery rows.
const oldBids = structuredClone(decoded.data)
for (const bid of oldBids.steps.bids) delete bid.lead_time
delete oldBids.steps.level.delivery
assert.match(render(Bids, { run: oldBids, onRetry() {} }), /lead time not stated/)
scheduled.steps.bids[0].lead_time.cite.verified = false
assert.match(render(Bids, { run: scheduled, onRetry() {} }), /Lead time quote is unverified/)

// New nested fields must cross the same transport boundary as the old fields.
globalThis.fetch = async () => Response.json(scheduled)
assert.equal((await getRun('reference')).data.steps.dates.error, null)
for (const [step, corrupt] of [
  ['dates', data => { data.steps.dates.results[0].drivers = 'bad' }],
  ['dates', data => { data.steps.dates.results[0].rank = -1 }],
  ['level', data => { data.steps.level.delivery[0].state = 'unknown' }],
  ['bids', data => { data.steps.bids[0].lead_time.weeks_min = 30 }],
]) {
  const malformed = structuredClone(scheduled)
  corrupt(malformed)
  globalThis.fetch = async () => Response.json(malformed)
  assert.ok((await getRun('reference')).data.steps[step].error)
}
globalThis.fetch = originalFetch

const formulaRun = structuredClone(decoded.data)
const formulaItem = formulaRun.steps.dates.results[0].item
formulaRun.steps.schedule = { rows: [
  { row: 2, activity: '=HYPERLINK("http://evil.example","Click")', need_by: '2027-10-04', item: formulaItem },
] }
const formulaHtml = render(Schedule, { run: formulaRun, onRetry() {} })
assert.ok(formulaHtml.includes("'=HYPERLINK") || formulaHtml.includes('&#39;=HYPERLINK') || formulaHtml.includes('&#x27;=HYPERLINK'), 'a formula activity is shown as text with a leading apostrophe')
assert.match(formulaHtml, /row 2/)
assert.doesNotMatch(formulaHtml, /<a [^>]*evil\.example/)
const heldPlan = structuredClone(decoded.data)
heldPlan.steps.dates.recovery = {
  state: 'needs_human', picks: ['t1: substitute offer 2'], total_premium: 18500, currency: 'USD',
  lines: ['t1: expedite offer 1: not eligible, late'], open_items: ['Supplier: confirm the substitute'], confidence: 0.4,
}
const heldHtml = render(Schedule, { run: heldPlan, onRetry() {} })
assert.match(heldHtml, /<h2>Recovery plan<\/h2>/)
assert.match(heldHtml, /Needs a person/)
assert.doesNotMatch(heldHtml, /<h2>Needs a person<\/h2>/)
assert.match(heldHtml, /Clear these lines before an offer is used\./)
assert.match(heldHtml, /Offer the plan would use once cleared/)
assert.match(heldHtml, /Premium \(not confirmed\)/)
assert.match(heldHtml, /Why an offer was not used/)
assert.match(heldHtml, /not eligible, late/)
assert.match(heldHtml, /with the substitute/)
const firmPlan = structuredClone(decoded.data)
firmPlan.steps.dates.recovery = {
  state: 'firm', picks: ['t1: air_freight offer 3'], total_premium: 9200, currency: 'USD',
  lines: ['t1: expedite offer 1: not eligible, quote missing'], open_items: [], confidence: 0.9,
}
const firmHtml = render(Schedule, { run: firmPlan, onRetry() {} })
assert.match(firmHtml, /<h2>Recovery plan<\/h2>/)
assert.match(firmHtml, /Not confirmed yet: ask whether each quoted price is the whole price before paying\./)
{
  const free = structuredClone(firmPlan)
  free.steps.dates.recovery.total_premium = 0
  assert.match(render(Schedule, { run: free, onRetry() {} }), /Firm: the chosen offers are quoted at no cost\./)
}
assert.match(firmHtml, /Chosen offers/)
assert.doesNotMatch(firmHtml, /Held for a person/)
assert.doesNotMatch(firmHtml, /Clear these lines before an offer is used/)
assert.doesNotMatch(firmHtml, /Premium \(not confirmed\)/)
assert.match(firmHtml, /Why an offer was not used/)
assert.match(firmHtml, /not eligible, quote missing/)
assert.match(firmHtml, /with the air freight/)
{
  // A comparison saved before the confirmation clause existed is shown with it; a current one is not doubled.
  const legacy = structuredClone(firmPlan)
  const old = 't1: premium USD 9,200 vs liquidated damages USD 2,500/day × 15 days avoided = USD 37,500 (ours_po_excerpt.pdf p1)'
  legacy.steps.dates.recovery.lines = [...legacy.steps.dates.recovery.lines, old,
    old.replace('p1)', 'p1; a person confirms the clause has no cap, condition or tier)').replace('t1:', 't2:')]
  const legacyHtml = render(Schedule, { run: legacy, onRetry() {} })
  assert.match(legacyHtml, /USD 37,500 \(ours_po_excerpt\.pdf p1\) \(a person confirms the clause has no cap, condition or tier\)/)
  assert.equal(legacyHtml.match(/a person confirms the clause has no cap, condition or tier/g).length, 2)
}
const quietFirm = structuredClone(decoded.data)
quietFirm.steps.dates.recovery = {
  state: 'firm', picks: [], total_premium: null, currency: null,
  lines: ['no item needs recovery: every item is on track'], open_items: [], confidence: 0.95,
}
const quietFirmHtml = render(Schedule, { run: quietFirm, onRetry() {} })
assert.doesNotMatch(quietFirmHtml, /Not confirmed yet: ask whether each quoted price is the whole price before paying\./)
assert.match(quietFirmHtml, /Every item is on time/)
assert.doesNotMatch(quietFirmHtml, /Why an offer was not used/)
const clearance = structuredClone(decoded.data)
clearance.steps.dates.recovery = {
  state: 'needs_human', picks: ['t1: expedite offer 2'], total_premium: 24000, currency: 'USD',
  lines: [
    'Supplier: confirm the 34-week expedite for t1 at USD 24,000 (ours_t1_expedite.pdf p1), valid until 2026-12-31',
    't1: substitute offer 1: not eligible, fault_duty:t1->msb1 is INVESTIGATE',
  ],
  open_items: ['Engineer: clear R014, fault duty screen t1->msb1 on t1 before paying for the expedite: the dates assume 1 resubmittal round'],
  confidence: 0.95,
}
const clearanceHtml = render(Schedule, { run: clearance, onRetry() {} })
assert.match(clearanceHtml, /confirm the 30-week lead time/)
assert.match(clearanceHtml, /with the expedite/)
assert.match(clearanceHtml, /confirm the 34-week expedite/)
assert.doesNotMatch(clearanceHtml, /confirm the 30-week lead time\.[^<]*with the expedite/)
assert.match(clearanceHtml, /not eligible, fault_duty/)
assert.match(clearanceHtml, /Engineer: clear R014, fault duty screen t1-(?:>|&gt;)msb1/)
const evidencePayload = structuredClone(decoded.data)
evidencePayload.steps.recovery_sub_2_check = structuredClone(evidencePayload.steps.submittal_ours_t1_submittal_rev0)
const strayScreen = structuredClone(evidencePayload.steps.interfaces.results[0])
strayScreen.rule = 'generator_ats'
strayScreen.from_package = 'gen'
strayScreen.to_package = 'ats'
strayScreen.state = 'INVESTIGATE'
strayScreen.inputs = []
evidencePayload.steps.recovery_sub_2_interfaces = structuredClone(evidencePayload.steps.interfaces)
evidencePayload.steps.recovery_sub_2_interfaces.results.push(structuredClone(strayScreen))
evidencePayload.steps.recovery_joint_interfaces = structuredClone(evidencePayload.steps.interfaces)
evidencePayload.steps.recovery_joint_interfaces.results.push(structuredClone(strayScreen))
evidencePayload.steps.recovery_sub_6_interfaces = { error: 'check_interfaces failed: inputs missing', run: { tool: 'check_interfaces' } }
evidencePayload.steps.recovery_sub_7_check = { error: 'check_submittal failed: document unreadable', run: { tool: 'check_submittal' } }
evidencePayload.steps.recovery_sub_9_check = { nope: true }
evidencePayload.steps.dates.recovery = heldPlan.steps.dates.recovery
evidencePayload.summary = { ...evidencePayload.summary, steps: [...(evidencePayload.summary.steps ?? []), { step: 'recovery_sub_2_check', error: 'should not count' }, { step: 'recovery_sub_4_check', skipped: "substitute document is the incumbent's submittal or the spec" }] }
globalThis.fetch = async () => Response.json(evidencePayload)
const evidenceLoaded = await getRun('reference')
globalThis.fetch = originalFetch
assert.ok(evidenceLoaded.data)
assert.equal(evidenceLoaded.data.steps.recovery_sub_2_check.doc, evidencePayload.steps.recovery_sub_2_check.doc)
assert.doesNotMatch(JSON.stringify(evidenceLoaded.data.steps.recovery_sub_2_check), /This step could not be read/)
assert.doesNotMatch(JSON.stringify(evidenceLoaded.data.steps.recovery_sub_9_check), /This step could not be read/)
assert.equal(evidenceLoaded.data.steps.recovery_sub_6_interfaces.error, 'check_interfaces failed: inputs missing')
assert.doesNotMatch(JSON.stringify(evidenceLoaded.data.steps.recovery_sub_6_interfaces), /This step could not be read/)
assert.equal(evidenceLoaded.data.steps.recovery_sub_7_check.error, 'check_submittal failed: document unreadable')
assert.doesNotMatch(JSON.stringify(evidenceLoaded.data.steps.recovery_sub_7_check), /This step could not be read/)
const { errorCount: countErrors, toolSteps: listedTools, packageRecords: listedPackages, runIssues: listedIssues, reviewItems: listedReviews } = await import('../src/domain/derive.ts')
assert.equal(countErrors(evidenceLoaded.data.summary, evidenceLoaded.data.steps), countErrors(decoded.data.summary, decoded.data.steps))
assert.ok(!listedTools(evidenceLoaded.data.steps).some(([key]) => key.startsWith('recovery_')))
assert.equal(listedPackages(evidenceLoaded.data).length, listedPackages(decoded.data).length)
assert.ok(!listedIssues(evidenceLoaded.data).some(row => row.step.startsWith('recovery_')))
assert.ok(!listedReviews(evidenceLoaded.data).some(item => item.reason.includes('document unreadable') || item.reason.includes('check_interfaces failed')))
const evidenceHtml = render(Schedule, { run: evidenceLoaded.data, onRetry() {} })
assert.match(evidenceHtml, /Offer 2 substitute check: ours_t1_submittal_rev0\.pdf/)
assert.match(evidenceHtml, /Offer 2 substitute check skipped: should not count/)
assert.match(evidenceHtml, /Offer 4 substitute check skipped: substitute document is the incumbent(?:'|&#39;|&#x27;)s submittal or the spec/)
assert.match(evidenceHtml, /Offer 2 interface check: 4 screens on t1, 0 not PASS/)
assert.doesNotMatch(evidenceHtml, /Offer 2 interface check: 5 screens/)
assert.match(evidenceHtml, /Joint interface check: 4 screens, 0 not PASS/)
assert.doesNotMatch(evidenceHtml, /Joint interface check: 5 screens/)
assert.match(evidenceHtml, /Offer 7 substitute check failed: check_submittal failed: document unreadable/)
assert.match(evidenceHtml, /Offer 6 interface check failed: check_interfaces failed: inputs missing/)
assert.doesNotMatch(evidenceHtml, /This step could not be read/)
const evidenceRuns = render(Runs, { run: evidenceLoaded.data, onRetry() {}, onOpened() {} })
assert.doesNotMatch(evidenceRuns, /recovery_sub_/)
assert.doesNotMatch(evidenceRuns, /substitute check skipped/)
assert.doesNotMatch(evidenceRuns, /substitute check failed/)
assert.doesNotMatch(evidenceRuns, /interface check failed/)
assert.doesNotMatch(evidenceRuns, /This step could not be read/)
console.log('Render checks passed: ranked Schedule cards, actions, submit-by, drivers, finding links, Delivery row, price/delivery options, legacy data and transport guards.')
console.log('Render checks passed: escaped formula activity, held and firm recovery cards, and a recovery_sub step that is not unreadable.')

// Equivalents keeps the find_equivalents shape: ALT-A supported, ALT-B short on fault duty. Fields copied from a real equivalents.json.
const equivalentScreen = (rule, state, result, limit, margin) => ({
  rule, from_package: 't1', to_package: 'msb1', state, inputs: [], calc: '',
  result, limit, margin_pct: margin, assumptions: [], needs: [], action: '', confidence: state === 'INVESTIGATE' ? 0.8 : 0.9,
})
const equivalentCandidate = (id, model, state, rank, gate, warnings, screens, openRows) => ({
  id, doc: `${id}.pdf`, manufacturer: 'SAMPLE', model, sample: true, state, rank,
  open_rows: openRows, unchecked_rows: 0,
  rows: state === 'falls_short' ? [{ kind: 'screen', ref: 'fault_duty:t1->msb1', state: 'INVESTIGATE', reason: 'Isc above the PASS line', confidence: 0.8, cite: null }] : [],
  gate, blockers: state === 'falls_short' ? ['applicable screens not all PASS with nothing needed: fault_duty:t1->msb1'] : [],
  warnings,
  package: { package: 't1', type: 'transformer', doc: `${id}.pdf`, supplier_doc: true, values: { impedance_min_pct: state === 'supported' ? { value: 6.475, unit: '%', confidence: 0.9, cite: { doc: `${id}.pdf`, page: 1, quote: 'Guaranteed minimum impedance 6.475 percent', verified: true } } : null } },
  screens, confidence: state === 'falls_short' ? 0.8 : 0.7, error: null,
})
const equivalentsPayload = structuredClone(decoded.data)
equivalentsPayload.steps.equivalents = {
  package: 't1', package_type: 'transformer', library: 'library', verdict: 'equivalent_found',
  candidates: [
    equivalentCandidate('sample_t1_alt_a', 'ALT-A', 'supported', 1, '', [], [
      equivalentScreen('fault_duty', 'PASS', 55.7, 65, 14.3),
      equivalentScreen('voltage_match', 'PASS', null, null, null),
    ], 0),
    equivalentCandidate('sample_t1_alt_b', 'ALT-B', 'falls_short', 2, 'fault_duty:t1->msb1 is INVESTIGATE', ['impedance_min_pct: not found; confirm the parameter'], [
      equivalentScreen('fault_duty', 'INVESTIGATE', 67.8, 65, -4.4),
    ], 1),
  ],
  skipped: [], needs_human: [],
  run: { tool: 'find_equivalents', model: 'gpt-6.1-terra', input_tokens: 0, output_tokens: 0, cost_usd: 0, cost_known: true, seconds: 0.38, cache_hits: 8, log_id: 'e2fa3cd226b74a9792744c5174fe1ba8' },
  error: null,
}
equivalentsPayload.steps.recovery_sub_2_check = structuredClone(equivalentsPayload.steps.submittal_ours_t1_submittal_rev0)
globalThis.fetch = async () => Response.json(equivalentsPayload)
const equivalentsLoaded = await getRun('reference')
globalThis.fetch = originalFetch
assert.ok(equivalentsLoaded.data)
assert.equal(equivalentsLoaded.data.steps.equivalents.verdict, 'equivalent_found')
assert.equal(equivalentsLoaded.data.steps.equivalents.candidates[0].state, 'supported')
assert.equal(equivalentsLoaded.data.steps.equivalents.candidates[1].gate, 'fault_duty:t1->msb1 is INVESTIGATE')
assert.doesNotMatch(JSON.stringify(equivalentsLoaded.data.steps.equivalents), /This step could not be read/)
assert.equal(equivalentsLoaded.data.steps.recovery_sub_2_check.doc, equivalentsPayload.steps.recovery_sub_2_check.doc)
assert.doesNotMatch(JSON.stringify(equivalentsLoaded.data.steps.recovery_sub_2_check), /This step could not be read/)
const equivalentsRun = equivalentsLoaded.data
equivalentsRun.steps.dates.recovery = {
  state: 'firm', picks: [], total_premium: null, currency: null,
  lines: ['no item needs recovery: every item is on track'], open_items: [], confidence: 0.95,
}
const equivalentsHtml = render(Schedule, { run: equivalentsRun, onRetry() {} })
assert.ok(equivalentsHtml.indexOf('<h2>Recovery plan</h2>') < equivalentsHtml.indexOf('<h2>Equivalents in the library</h2>'), 'Equivalents sits directly below the recovery card')
assert.match(equivalentsHtml, /ALT-A/)
assert.match(equivalentsHtml, /supported/)
assert.match(equivalentsHtml, /fault_duty PASS 55\.7 \/ 65 kA/)
assert.match(equivalentsHtml, /ALT-B/)
assert.match(equivalentsHtml, /falls_short/)
assert.match(equivalentsHtml, /fault_duty:t1-(?:>|&gt;)msb1 is INVESTIGATE/)
assert.match(equivalentsHtml, /Equivalent found/)
assert.match(equivalentsHtml, /<h3>Blockers<\/h3>[\s\S]*applicable screens not all PASS with nothing needed: fault_duty:t1-(?:>|&gt;)msb1/)
assert.equal((equivalentsHtml.match(/<h3>Blockers<\/h3>/g) ?? []).length, 1)
assert.match(equivalentsHtml, /Sample sheet/)
assert.match(equivalentsHtml, /A supported sheet is a candidate for an engineer, not an approval\./)
const { runIssues: equivalentsIssues } = await import('../src/domain/derive.ts')
assert.ok(!equivalentsIssues(equivalentsRun).some(row => row.step === 'equivalents'))
const equivalentsRuns = render(Runs, { run: equivalentsRun, onRetry() {}, onOpened() {} })
assert.doesNotMatch(equivalentsRuns, /This step could not be read/)
assert.doesNotMatch(equivalentsRuns, />equivalents</)
const withoutEquivalents = structuredClone(equivalentsRun)
delete withoutEquivalents.steps.equivalents
assert.doesNotMatch(render(Schedule, { run: withoutEquivalents, onRetry() {} }), /Equivalents in the library/)
const humanRun = structuredClone(equivalentsRun)
humanRun.steps.equivalents.candidates[1].state = 'needs_human'
humanRun.steps.equivalents.candidates[1].blockers = ['notes for a person: 1 (see warnings)']
const humanHtml = render(Schedule, { run: humanRun, onRetry() {} })
assert.match(humanHtml, /needs_human/)
assert.match(humanHtml, /<h3>Blockers<\/h3>[\s\S]*notes for a person: 1 \(see warnings\)/)
console.log('Render checks passed: equivalents card for ALT-A supported and ALT-B falls_short, and no card when the step is absent.')

const malformedEquivalents = [
  ['(a) equivalent_found with no candidates', step => { step.candidates = [] }],
  ['(b) supported with unchecked_rows 1', step => { step.candidates[0].unchecked_rows = 1 }],
  ['(c) supported with an INVESTIGATE screen', step => { step.candidates[0].screens[0].state = 'INVESTIGATE' }],
  ['(d) supported with a blocker', step => { step.candidates[0].blockers = ['open rows: 1'] }],
  ['(e) supported with an error', step => { step.candidates[0].error = 'the check failed' }],
  ['(f) state ["supported"]', step => { step.candidates[0].state = ['supported'] }],
  ['(g) no_verified_equivalent while a supported candidate exists', step => { step.verdict = 'no_verified_equivalent' }],
  ['(h) a screen with needs on a supported candidate', step => { step.candidates[0].screens[0].needs = ['confirm the tap'] }],
  ['(i) supported with no package', step => { step.candidates[0].package = null }],
  ['(j) supported with an open row count', step => { step.candidates[0].open_rows = 1 }],
  ['(k) supported with a listed row', step => { step.candidates[0].rows = [{ kind: 'finding', ref: 'R014', state: 'deviates', reason: 'aluminum windings' }] }],
  ['(l) supported with a warning', step => { step.candidates[0].warnings = ['impedance_min_pct: not found; confirm the parameter'] }],
  ['(m) supported above its weakest screen', step => { step.candidates[0].confidence = 1 }],
  ['(n) supported package of another type', step => { step.candidates[0].package.type = step.package_type === 'switchboard' ? 'transformer' : 'switchboard' }],
  ['(o) falls_short ranked above supported', step => { step.candidates.reverse() }],
  ['(p) rank starting at 0', step => { step.candidates.forEach((c, i) => { c.rank = i }) }],
  ['(r) supported below the 0.70 floor', step => { step.candidates[0].confidence = 0.01 }],
  ['(s) supported screens that do not name the package', step => { step.candidates[0].screens.forEach(screen => { screen.from_package = 'other'; screen.to_package = 'other2'; screen.inputs = [] }) }],
  ['(t) supported record of another package', step => { step.candidates[0].package.package = 'other' }],
  ['(u) repeated candidate id', step => { step.candidates[1].id = step.candidates[0].id }],
  ['(w) supported PASS screen at another confidence', step => { step.candidates[0].screens.forEach(screen => { screen.confidence = 1 }); step.candidates[0].confidence = 1 }],
  ['(x) more than 12 candidates', step => {
    const extra = Array.from({ length: 12 }, (_, i) => ({ ...structuredClone(step.candidates[1]), id: `zz_${String(i).padStart(2, '0')}` }))
    step.candidates = [...step.candidates, ...extra].map((c, i) => ({ ...c, rank: i + 1 }))
  }],
  ['(q) falls_short edited to supported, warnings kept', step => {
    const b = step.candidates[1]; b.state = 'supported'; b.gate = ''; b.blockers = []
    b.screens.forEach(screen => { screen.state = 'PASS'; screen.needs = [] })
  }],
]
for (const [label, mutate] of malformedEquivalents) {
  const payload = structuredClone(equivalentsPayload)
  mutate(payload.steps.equivalents)
  globalThis.fetch = async () => Response.json(payload)
  try {
    const loaded = await getRun('reference')
    assert.ok(loaded.data, label)
    assert.match(JSON.stringify(loaded.data.steps.equivalents), /This step could not be read/, label)
    assert.doesNotMatch(render(Schedule, { run: loaded.data, onRetry() {} }), /Equivalent found/, label)
  } finally {
    globalThis.fetch = originalFetch
  }
}
console.log('Render checks passed: malformed equivalents are unreadable and do not say Equivalent found.')
{
  // (v) An error beside candidates: the client keeps the error text; no card and no "Equivalent found".
  const payload = structuredClone(equivalentsPayload)
  payload.steps.equivalents.error = 'the library could not be read'
  globalThis.fetch = async () => Response.json(payload)
  try {
    const loaded = await getRun('reference')
    assert.ok(loaded.data)
    assert.doesNotMatch(render(Schedule, { run: loaded.data, onRetry() {} }), /Equivalent found|Equivalents in the library/)
  } finally {
    globalThis.fetch = originalFetch
  }
}

{
  const payload = structuredClone(equivalentsPayload)
  payload.steps.equivalents.verdict = 'no_verified_equivalent'
  payload.steps.equivalents.candidates = [{
    id: 'missing_sheet', doc: 'missing_sheet.pdf', manufacturer: '', model: '', sample: false,
    state: 'needs_human', rank: 1, open_rows: 0, unchecked_rows: 0, rows: [], gate: '',
    blockers: ['document could not be read'], warnings: [], package: null, screens: [],
    confidence: 0.95, error: 'document could not be read',
  }]
  globalThis.fetch = async () => Response.json(payload)
  const loaded = await getRun('reference')
  globalThis.fetch = originalFetch
  assert.ok(loaded.data)
  assert.equal(loaded.data.steps.equivalents.verdict, 'no_verified_equivalent')
  assert.equal(loaded.data.steps.equivalents.candidates[0].state, 'needs_human')
  assert.doesNotMatch(JSON.stringify(loaded.data.steps.equivalents), /This step could not be read/)
  const html = render(Schedule, { run: loaded.data, onRetry() {} })
  assert.match(html, /No verified equivalent/)
  assert.match(html, /<h3>Blockers<\/h3>[\s\S]*document could not be read/)
  assert.doesNotMatch(html, /Equivalent found/)
  console.log('Render checks passed: a needs_human sheet with an error and no screens stays readable and lists blockers.')
}

// CF3: every decision carries a person's name.
{
  const { setReviewer, reviewerLabel } = await import('../src/state/reviewer.ts')
  const { default: ComplianceScreen } = await import('../src/screens/compliance.tsx')
  const { default: NeedsScreen } = await import('../src/screens/needs.tsx')
  const screens = () => [
    renderToStaticMarkup(React.createElement(ComplianceScreen, { run: decoded.data, query: new URLSearchParams(), onRetry() {}, onReviewed() {} })),
    renderToStaticMarkup(React.createElement(NeedsScreen, { run: decoded.data, query: new URLSearchParams(), onReviewed() {} })),
  ]
  const action = /<button[^>]*>(?:Accept|Resolve…)<\/button>/
  for (const html of screens()) {
    assert.match(html, /data-reviewer="needed"[\s\S]*Your name/, 'asks for a name before any decision')
    assert.match(html.match(action)[0], /disabled=""/, 'decision buttons are disabled without a name')
  }
  setReviewer('Riddhi K')
  for (const html of screens()) {
    assert.match(html, /data-reviewer="set"[\s\S]*Recording as <span[^>]*>Riddhi K<\/span>/)
    assert.doesNotMatch(html.match(action)[0], /disabled=""/, 'enabled once a name is set')
  }
  setReviewer('')
  assert.equal(reviewerLabel({ reviewer: 'Local reviewer' }), 'unnamed (recorded before names were required)')
  assert.equal(reviewerLabel({ reviewer: '' }), 'unnamed (recorded before names were required)')
  assert.equal(reviewerLabel({ reviewer: ' Kashmira M ' }), 'Kashmira M')
  console.log('Reviewer checks passed: name asked first, buttons gated, name recorded, older records labelled.')
}

// CF2: the export says how many decisions are still open, on Bids and on Needs.
{
  const { default: BidsScreen } = await import('../src/screens/bids.tsx')
  const { default: NeedsScreen } = await import('../src/screens/needs.tsx')
  const { openItems } = await import('../src/domain/derive.ts')
  const open = openItems(decoded.data).length
  const bids = renderToStaticMarkup(React.createElement(BidsScreen, { run: decoded.data, onRetry() {} }))
  assert.ok(bids.includes(`data-open-decisions="${open}">${open} open decisions`) && bids.includes('Export to Excel'))
  const needs = renderToStaticMarkup(React.createElement(NeedsScreen, { run: decoded.data, query: new URLSearchParams(), onReviewed() {} }))
  assert.match(needs, /<header[\s\S]*?Export to Excel[\s\S]*?<\/header>/, 'Needs offers the export in its header')
  assert.doesNotMatch(needs, /data-open-decisions/, 'the header already states the count')
  console.log('Export checks passed: open count beside the download on Bids, download on Needs.')
}

// CF4: inside Docker the MCP card leads with HTTP and shows no container path.
{
  const { McpBlocks } = await import('../src/components/trace.tsx')
  const stdio = path => ({ mcpServers: { interlock: { command: 'uv', args: ['--directory', path, 'run', 'interlock', 'serve'] } } })
  const url = 'http://127.0.0.1:8765/mcp'
  const docker = renderToStaticMarkup(React.createElement(McpBlocks, { info: { mode: 'container', stdio: stdio('/path/to/interlock'),
    http: { command: 'docker compose up interlock', url }, tools: [] } }))
  assert.ok(docker.indexOf('Streamable HTTP (Docker)') < docker.indexOf('stdio, from a local clone'), 'HTTP first in Docker')
  assert.ok(docker.includes('docker compose up interlock') && !docker.includes('/app'))
  const local = renderToStaticMarkup(React.createElement(McpBlocks, { info: { mode: 'local', stdio: stdio('F:/ours/interlock'),
    http: { command: 'uv run interlock serve --http', url }, tools: [] } }))
  assert.ok(local.indexOf('stdio (Claude Desktop, Amber)') < local.indexOf('Streamable HTTP'), 'stdio first on a local checkout')
  console.log('MCP card checks passed: HTTP first in Docker, stdio first on a local checkout.')
}

// CF8: calls made over MCP outside a project run are listed newest first, each with its model calls.
{
  const { TraceCard } = await import('../src/components/trace.tsx')
  const tool = (id, t, name) => ({ kind: 'tool', run_id: id, tool: name, time: t, seconds: 1, cost_usd: 0, error: null, parent_id: null })
  const records = [tool('a', '2026-11-27T10:00:00Z', 'extract_requirements'), tool('b', '2026-11-27T11:00:00Z', 'level_bids'),
    { kind: 'model', call_id: 'a', time: '2026-11-27T09:59:59Z', seconds: 1, cost_usd: 0.01, cost_known: true, input_tokens: 5, output_tokens: 3, cached: false }]
  const html = renderToStaticMarkup(React.createElement(TraceCard, { title: 'Recent MCP calls', recent: true, steps: {}, empty: '',
    trace: { result: { data: { records, available: true }, error: null }, retry() {} } }))
  assert.ok(html.indexOf('level_bids') < html.indexOf('extract_requirements'), 'newest first')
  assert.match(html, /returned to the caller/)
  assert.match(html, /2 tool calls · 1 model calls/)
  assert.doesNotMatch(html, /not linked to a tool call/)
  const runs = renderToStaticMarkup(React.createElement((await import('../src/screens/runs.tsx')).default, { run: decoded.data, onOpened() {}, onRetry() {} }))
  assert.match(runs, /Recent MCP calls/)
  console.log('Recent MCP calls checks passed: newest first, model calls linked, card on Runs.')
}
