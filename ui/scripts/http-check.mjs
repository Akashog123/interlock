import assert from 'node:assert/strict'
import { getConfig, getPage, getRun, getRuns, saveReview } from '../src/api/client.ts'

// Use only a disposable copy of the reference run; this check appends reviews.
const base = process.env.UI_CHECK_URL ?? 'http://127.0.0.1:8773'
const originalFetch = globalThis.fetch
globalThis.fetch = (url, init) => originalFetch(new URL(url, base), init)
try {
  assert.ok((await getConfig()).data)
  const runs = await getRuns()
  assert.ok(runs.data?.some(run => run.id === 'reference'))
  const initial = await getRun('reference')
  assert.ok(initial.data)
  const finding = initial.data.steps.submittal_ours_t1_submittal_rev1_substitution.findings.find(row => row.requirement_id === 'R013')
  assert.ok(finding.evidence?.verified)
  const page = await getPage(finding.evidence.doc, finding.evidence.page, finding.evidence.quote)
  assert.equal(page.data?.highlight, true)
  URL.revokeObjectURL(page.data.url)
  const absent = await getPage(finding.evidence.doc, finding.evidence.page, 'A passage that does not exist on this page')
  assert.equal(absent.data?.highlight, false)
  URL.revokeObjectURL(absent.data.url)
  const key = 'finding:submittal_ours_t1_submittal_rev1_substitution:R013'
  assert.ok((await saveReview('reference', { key, decision: 'accept', note: '', reviewer: 'UI verification' })).data)
  assert.ok((await saveReview('reference', { key, decision: 'override', note: 'needs_human: Confirm the winding material with the engineer.', reviewer: 'UI verification' })).data)
  const reloaded = await getRun('reference')
  assert.equal(reloaded.data.reviews.filter(review => review.key === key).at(-1).decision, 'override')
  const ui = await originalFetch(base)
  assert.match(await ui.text(), /Procurement review/)
  console.log('HTTP checks passed: config, runs, verified page highlights, absent highlights, accept/override persistence and built UI.')
} finally { globalThis.fetch = originalFetch }
