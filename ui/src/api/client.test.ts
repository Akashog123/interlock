import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { getConfig, getRun, getRuns, getPage, saveReview, startDemo, getRunStatus, pollRun } from './client.ts'
import { request } from './http.ts'
import { stepError } from '../domain/derive.ts'

const original = globalThis.fetch
try {
  globalThis.fetch = async () => { throw new Error('offline') }
  assert.deepEqual(await request('/api/runs'), { data: null, error: 'Could not load this information. Please retry.', status: null })
  globalThis.fetch = async () => new Response('unavailable', { status: 503 })
  assert.match((await request('/api/runs')).error ?? '', /503/)
  globalThis.fetch = async () => new Response('not json')
  assert.deepEqual(await request('/api/runs'), { data: null, error: 'Could not load this information. Please retry.', status: 200 })
  globalThis.fetch = async () => Response.json({})
  assert.ok((await getRuns()).error)
  assert.ok((await getRun('test')).error)
  globalThis.fetch = async () => Response.json({ provider: 'openai', model: null, key_set: false, offline: true })
  assert.equal((await getConfig()).data?.offline, true)
  globalThis.fetch = async () => Response.json({ summary: {}, steps: { interfaces: {} }, reviews: [] })
  assert.ok((await getRun('test')).data?.steps.interfaces.error)
  globalThis.fetch = async () => Response.json({ summary: {}, steps: { submittal_ours: { error: '' } }, reviews: [] })
  assert.ok((await getRun('test')).data?.steps.submittal_ours.error)
  globalThis.fetch = async () => Response.json({ summary: {}, steps: { interfaces: { results: [null] } }, reviews: [] })
  assert.ok((await getRun('test')).data?.steps.interfaces.error)
  globalThis.fetch = async () => Response.json({ summary: {}, steps: {}, reviews: [null] })
  assert.ok((await getRun('test')).error)
  globalThis.fetch = async () => Response.json({ summary: { cost_usd: 'missing' }, steps: {}, reviews: [] })
  assert.ok((await getRun('test')).error)
  globalThis.fetch = async () => Response.json({ summary: {}, steps: { extract: { error: 'Document is missing' } }, reviews: [] })
  assert.equal((await getRun('test')).data?.steps.extract.error, 'Document is missing')
  globalThis.fetch = async () => new Response('page', { headers: { 'Content-Type': 'image/png', 'X-Highlight': 'none' } })
  const page = await getPage('ours_spec.pdf', 1, 'quote')
  assert.equal(page.data?.highlight, false)
  assert.equal(page.data?.ocr, false)
  if (page.data) URL.revokeObjectURL(page.data.url)
  globalThis.fetch = async () => new Response('page', { headers: { 'Content-Type': 'image/png', 'X-Highlight': 'found', 'X-Text-Source': 'ocr' } })
  const scanned = await getPage('scan.pdf', 1, 'quote')
  assert.equal(scanned.data?.ocr, true)
  if (scanned.data) URL.revokeObjectURL(scanned.data.url)
  globalThis.fetch = async () => new Response('html', { headers: { 'Content-Type': 'text/html' } })
  assert.ok((await getPage('ours_spec.pdf', 1, 'quote')).error)
  globalThis.fetch = async () => Response.json({ state: 'surprise' })
  assert.ok((await getRunStatus('ours')).error)
  globalThis.fetch = async () => Response.json({ state: 'unknown', error: null })
  assert.equal((await getRunStatus('ours')).data?.state, 'unknown')
  globalThis.fetch = async () => Response.json({ state: 'running', error: null })
  assert.equal((await getRunStatus('ours')).data?.state, 'running')
  globalThis.fetch = async () => Response.json({ state: 'done', error: null })
  assert.equal((await getRunStatus('ours')).data?.state, 'done')
  globalThis.fetch = async () => Response.json({ state: 'failed', error: 'No document' })
  assert.equal((await getRunStatus('ours')).data?.error, 'No document')
  globalThis.fetch = async (url, init) => {
    assert.equal(url, '/api/runs')
    if (!init) return Response.json([])
    assert.equal(init?.method, 'POST')
    assert.deepEqual(JSON.parse(String(init?.body)), { name: 'demo-20261118-1402', manifest: 'examples/demo/project.json' })
    return Response.json({ id: 'demo-20261118-1402', state: 'running' }, { status: 202 })
  }
  assert.ok((await startDemo('demo-20261118-1402')).data)
  let posts = 0
  globalThis.fetch = async (_url, init) => { assert.equal(init?.method, 'POST'); posts++; return Response.json({ error: 'a run with this name already exists' }, { status: 409 }) }
  assert.equal((await startDemo('ours')).error, 'A run with this name already exists. Wait until the next minute before running the demo again.')
  assert.equal(posts, 1, 'The server atomically owns collision detection; no pre-check request')
  globalThis.fetch = async () => Response.json({ error: 'reviewer name is required' }, { status: 400 })
  assert.equal((await saveReview('ours', { key: 'finding:ours', decision: 'accept', note: '', reviewer: '' })).error, 'Reviewer name is required.')
  assert.equal((await request('/api/runs')).status, 400)
  globalThis.fetch = async (url, init) => {
    assert.equal(url, '/api/runs/our%20run/reviews')
    const record = JSON.parse(String(init?.body))
    assert.equal(record.key, 'interface:fault_duty:source->board')
    return Response.json({ ...record, time: '2026-11-18T12:00:00Z' }, { status: 201 })
  }
  for (const decision of ['resolve', 'reopen'] as const) assert.equal((await saveReview('our run', { key: 'interface:fault_duty:source->board', decision, note: 'Checked.', reviewer: 'Engineer' })).data?.decision, decision)
  const savedReview = { key: 'finding:submittal_ours:R001', decision: 'accept', note: '', reviewer: 'Engineer', time: '2026-11-18T12:00:00Z' }
  let serverReviews = [savedReview]
  globalThis.fetch = async () => Response.json({ summary: {}, steps: {}, reviews: serverReviews })
  assert.equal((await getRun('ours')).data?.reviews[0].decision, 'accept')
  serverReviews = []
  assert.deepEqual((await getRun('ours')).data?.reviews, [], 'Reload reflects review deletion on the server')
  globalThis.fetch = async () => Response.json([{ id: 'ours' }])
  assert.ok((await getRuns()).data, 'A missing project name can fall back to the spec in run details')
  globalThis.fetch = async () => Response.json({ summary: {}, revisions: [{ old: 'ours_old.pdf', new: 'ours_new.pdf' }], steps: {}, reviews: [] })
  assert.equal((await getRun('ours')).data?.revisions?.[0].new, 'ours_new.pdf')
  globalThis.fetch = async () => Response.json({ summary: {}, steps: { changes_0: { run: { tool: 'check_changes' }, rerun: [], untouched: [], needs_human: [] } }, reviews: [] })
  assert.ok((await getRun('ours')).data?.steps.changes_0.error)
  globalThis.fetch = async () => Response.json({ summary: { steps: [null] }, steps: {}, reviews: [] })
  assert.ok((await getRun('ours')).error)
  globalThis.fetch = async () => Response.json([{ id: 'ours', project: 'ours', steps: [null] }])
  assert.ok((await getRuns()).error)
  globalThis.fetch = async (_url, init) => Response.json(init ? { id: 'some-other-run', state: 'running' } : [])
  assert.ok((await startDemo('ours')).error)
  const proof = Object.fromEntries(['reverify', 'scorecard'].map(key => [key, JSON.parse(readFileSync(new URL(`../../fixtures/demo_run/${key}.json`, import.meta.url), 'utf8'))]))
  globalThis.fetch = async () => Response.json({ summary: {}, steps: proof, reviews: [] })
  assert.deepEqual((await getRun('ours')).data?.steps, proof, 'Both proof fixtures are accepted unchanged')
  const invalidProof: [string, (value: typeof proof[string]) => void][] = [
    ['reverify', value => { value.total = -1 }],
    ['reverify', value => { value.found = 1.5 }],
    ['reverify', value => { value.found = value.total + 1 }],
    ['reverify', value => { value.total = '460' }],
    ['reverify', value => { delete value.summary }],
    ['reverify', value => { value.failures = [null] }],
    ['reverify', value => { value.failures = [{ file: 'ours.json', location: '$', reason: 1 }] }],
    ['reverify', value => { value.failures = [{ file: 'ours.json', location: '$', reason: 'Check page', page: '1' }] }],
    ['scorecard', value => { value.set = null }],
    ['scorecard', value => { value.synthetic = 'true' }],
    ['scorecard', value => { value.metrics = [] }],
    ['scorecard', value => { value.metrics.A1 = null }],
    ['scorecard', value => { value.metrics.A1.id = 'A2' }],
    ['scorecard', value => { value.metrics.A1.status = 'UNKNOWN' }],
    ['scorecard', value => { delete value.metrics.A1.reason }],
    ['scorecard', value => { value.metrics.A1.value = true }],
    ['scorecard', value => { value.metrics.A6.value.precision = '1' }],
    ['scorecard', value => { value.metrics.A6.value.precision = { value: 1 } }],
    ['scorecard', value => { value.metrics.B2.value.check_changes.seconds = '0' }],
    ['scorecard', value => { value.reliability.buckets = [null] }],
    ['scorecard', value => { value.reliability.buckets[0].count = -1 }],
    ['scorecard', value => { value.reliability.buckets[0].accuracy = 1.1 }],
    ['scorecard', value => { value.reliability.buckets[0].mean_confidence = '0.8' }],
    ['scorecard', value => { value.reliability.buckets[0].within_target = 'yes' }],
  ]
  for (const [key, breakValue] of invalidProof) {
    const value = structuredClone(proof[key])
    breakValue(value)
    globalThis.fetch = async () => Response.json({ summary: {}, steps: { ...proof, [key]: value }, reviews: [] })
    const result = await getRun('ours')
    assert.ok(result.data, 'Unreadable proof does not discard the run')
    assert.ok(stepError(result.data.steps[key]), `Malformed ${key} stays a local error`)
    assert.equal(stepError(result.data.steps[key === 'reverify' ? 'scorecard' : 'reverify']), null)
  }
  for (const value of [null, [], 'unreadable', { error: 'Proof could not be saved.' }]) {
    globalThis.fetch = async () => Response.json({ summary: {}, steps: { reverify: value, scorecard: value }, reviews: [] })
    const result = await getRun('ours')
    assert.ok(stepError(result.data?.steps.reverify))
    assert.ok(stepError(result.data?.steps.scorecard))
  }
  const partial = structuredClone(proof)
  partial.reverify = { total: 0, found: 0, failures: [{ file: 'ours.json', location: '$', reason: 'File could not be read' }], summary: '0 of 0 quotes re-found' }
  partial.scorecard.metrics.A1.value = null
  partial.scorecard.metrics.A1.status = 'not run'
  partial.scorecard.reliability.buckets = []
  delete partial.scorecard.synthetic
  globalThis.fetch = async () => Response.json({ summary: {}, steps: partial, reviews: [] })
  assert.deepEqual((await getRun('ours')).data?.steps, partial, 'Empty reliability, null metrics and file errors without pages are valid')
  delete partial.scorecard.reliability
  globalThis.fetch = async () => Response.json({ summary: {}, steps: partial, reviews: [] })
  assert.equal(stepError((await getRun('ours')).data?.steps.scorecard), null, 'Early scorecards may have no reliability results')
  globalThis.fetch = async () => Response.json({ summary: {}, steps: {}, reviews: [] })
  assert.deepEqual((await getRun('ours')).data?.steps, {}, 'Older runs keep proof absent instead of inserting zeros')
  console.log('API checks passed: proof fixtures, malformed blocks, partial checks and older runs.')
  console.log('API checks passed: network, HTTP, JSON, malformed blocks and highlight states.')
  const transport = Object.fromEntries(['extract', 'changes_1'].map(key =>
    [key, JSON.parse(readFileSync(`fixtures/demo_run/${key}.json`, 'utf8'))]))
  transport.extract.run.cost_known = false
  transport.extract.requirements[0].confidence = .8
  transport.changes_1.study_update_request = 'OURS exact server draft'
  transport.changes_1.changes.forEach((change: { confidence?: number }) => { change.confidence = .9 })
  globalThis.fetch = async () => Response.json({ summary: { cost_known: false }, steps: transport, reviews: [] })
  const transported = await getRun('ours')
  assert.ok(transported.data)
  assert.deepEqual(transported.data.steps, transport)
  for (const [key, field, value] of [
    ['extract', 'confidence', '0.8'], ['extract', 'confidence', 1.1],
    ['changes_1', 'study_update_request', 3], ['changes_1', 'confidence', -.1],
    ['extract', 'cost_known', 'false'],
  ] as const) {
    const bad = structuredClone(transport)
    if (field === 'confidence') (key === 'extract' ? bad[key].requirements : bad[key].changes)[0][field] = value
    else if (field === 'cost_known') bad[key].run[field] = value
    else bad[key][field] = value
    globalThis.fetch = async () => Response.json({ summary: {}, steps: bad, reviews: [] })
    assert.ok(stepError((await getRun('ours')).data?.steps[key]))
  }
  globalThis.fetch = async () => Response.json({ summary: { cost_known: 'false' }, steps: {}, reviews: [] })
  assert.ok((await getRun('ours')).error)
  console.log('API checks passed: draft, confidence and cost flags survive transport; malformed fields are contained.')
} finally { globalThis.fetch = original }

const originalTimer = globalThis.setTimeout, originalClear = globalThis.clearTimeout
const timers = new Map<number, () => Promise<void>>()
let timerId = 0
const delays: number[] = []
try {
  globalThis.setTimeout = ((callback: () => Promise<void>, delay: number) => { delays.push(delay); timers.set(++timerId, callback); return timerId }) as unknown as typeof setTimeout
  globalThis.clearTimeout = ((id: number) => { timers.delete(id) }) as unknown as typeof clearTimeout
  const tick = async () => { const [id, callback] = timers.entries().next().value!; timers.delete(id); await callback() }
  const states: string[] = [], errors: string[] = []
  globalThis.fetch = async () => Response.json({ state: 'running', error: null })
  const stop = pollRun('ours', status => states.push(status.state), error => errors.push(error))
  assert.equal(timers.size, 1)
  await tick()
  assert.deepEqual(states, ['running'])
  assert.equal(timers.size, 1)
  globalThis.fetch = async () => { throw new Error('offline') }
  await tick()
  assert.equal(errors.length, 1)
  assert.equal(timers.size, 1, 'Transient errors keep polling')
  globalThis.fetch = async () => Response.json({ state: 'done', error: null })
  await tick()
  assert.deepEqual(states, ['running', 'done'])
  assert.equal(timers.size, 0, 'Completion stops polling')
  stop()
  let finish!: (value: Response) => void
  globalThis.fetch = () => new Promise(resolve => { finish = resolve })
  const cancel = pollRun('ours', () => assert.fail('Late response was not discarded'), () => assert.fail('Late error was not discarded'))
  const pending = tick()
  cancel()
  finish(Response.json({ state: 'running', error: null }))
  await pending
  assert.equal(timers.size, 0)
  globalThis.fetch = async () => Response.json({ state: 'failed', error: 'No document' })
  pollRun('ours', status => states.push(status.state), () => assert.fail('Unexpected error'))
  await tick()
  assert.equal(states.at(-1), 'failed')
  assert.equal(timers.size, 0)
  globalThis.fetch = async () => Response.json({ state: 'unknown', error: null })
  pollRun('ours', status => states.push(status.state), () => assert.fail('Unknown is a terminal status, not a transport error'))
  await tick()
  assert.equal(states.at(-1), 'unknown')
  assert.equal(timers.size, 0, 'Restarted servers stop job monitoring')
  delays.length = 0
  globalThis.fetch = async () => { throw new Error('offline') }
  const beforeErrors = errors.length
  pollRun('ours', () => assert.fail('No status on network error'), error => errors.push(error))
  for (let i = 0; i < 4; i++) await tick()
  assert.equal(errors.length - beforeErrors, 4)
  assert.equal(timers.size, 0, 'Repeated errors are bounded')
  assert.deepEqual(delays, [3000, 3000, 6000, 12000], 'Repeated errors back off')
  delays.length = 0
  pollRun('ours', () => {}, () => {})
  await tick()
  globalThis.fetch = async () => Response.json({ state: 'running', error: null })
  await tick()
  globalThis.fetch = async () => { throw new Error('offline') }
  await tick()
  assert.deepEqual(delays, [3000, 3000, 3000, 3000], 'A successful response resets consecutive errors')
  timers.clear()
  console.log('Run monitor checks passed: 3-second polling, transient errors, completion, stopped runs and late-response cleanup.')
} finally { globalThis.fetch = original; globalThis.setTimeout = originalTimer; globalThis.clearTimeout = originalClear }

// A run still in progress (HTTP 409) reads as "still running", not as a load error.
{
  const { RUNNING } = await import('./client.ts')
  const saved = globalThis.fetch
  globalThis.fetch = async () => Response.json({ error: 'this run is still running' }, { status: 409 })
  assert.equal((await getRun('busy')).error, RUNNING)
  globalThis.fetch = async () => Response.json({ error: 'run not found' }, { status: 404 })
  assert.notEqual((await getRun('gone')).error, RUNNING)
  globalThis.fetch = async () => Response.json({ error: 'HTTP 409 was mentioned in this reason' }, { status: 400 })
  assert.notEqual((await getRun('mentioned')).error, RUNNING, 'Only the status code identifies a running run')
  globalThis.fetch = async () => Response.json({ error: 'document was not found' }, { status: 404 })
  assert.equal((await getPage('ours.pdf', 1, 'quote')).error, 'Document was not found.', 'Page errors share server reasons with JSON requests')
  globalThis.fetch = saved
  console.log('Running-run check passed: 409 reads as still running.')
}
