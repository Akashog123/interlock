import assert from 'node:assert/strict'
import { getConfig, getRun, getRuns, getPage, request, saveReview, startDemo, getRunStatus, pollRun } from './api.ts'

const original = globalThis.fetch
try {
  globalThis.fetch = async () => { throw new Error('offline') }
  assert.equal((await request('/api/runs')).data, null)
  globalThis.fetch = async () => new Response('unavailable', { status: 503 })
  assert.match((await request('/api/runs')).error ?? '', /503/)
  globalThis.fetch = async () => new Response('not json')
  assert.ok((await request('/api/runs')).error)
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
  if (page.data) URL.revokeObjectURL(page.data.url)
  globalThis.fetch = async () => new Response('html', { headers: { 'Content-Type': 'text/html' } })
  assert.ok((await getPage('ours_spec.pdf', 1, 'quote')).error)
  globalThis.fetch = async () => Response.json({ state: 'surprise' })
  assert.ok((await getRunStatus('ours')).error)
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
  globalThis.fetch = async (_url, init) => { if (init?.method === 'POST') posts++; return Response.json([{ id: 'ours', project: 'ours' }]) }
  assert.match((await startDemo('ours')).error ?? '', /already exists/)
  assert.equal(posts, 0, 'A saved run must not be overwritten on a same-minute rerun')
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
  console.log('API checks passed: network, HTTP, JSON, malformed blocks and highlight states.')
} finally { globalThis.fetch = original }

const originalTimer = globalThis.setTimeout, originalClear = globalThis.clearTimeout
const timers = new Map<number, () => Promise<void>>()
let timerId = 0
try {
  globalThis.setTimeout = ((callback: () => Promise<void>, delay: number) => { assert.equal(delay, 3000); timers.set(++timerId, callback); return timerId }) as unknown as typeof setTimeout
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
  console.log('Run monitor checks passed: 3-second polling, transient errors, completion, stopped runs and late-response cleanup.')
} finally { globalThis.fetch = original; globalThis.setTimeout = originalTimer; globalThis.clearTimeout = originalClear }
