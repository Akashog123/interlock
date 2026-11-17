import assert from 'node:assert/strict'
import { getConfig, getRun, getRuns, getPage, request } from './api.ts'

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
  console.log('API checks passed: network, HTTP, JSON, malformed blocks and highlight states.')
} finally { globalThis.fetch = original }
