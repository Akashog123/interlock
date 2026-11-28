import assert from 'node:assert/strict'
import { traceRows } from './derive.ts'
import type { RunData, TraceRecord } from './types.ts'

const at = (s: number) => new Date(Date.UTC(2026, 10, 25, 0, 0, s)).toISOString()
const tool = (id: string, end: number, seconds: number, extra: Partial<TraceRecord> = {}): TraceRecord =>
  ({ kind: 'tool', run_id: id, tool: `tool_${id}`, time: at(end), seconds, cost_usd: 0, error: null, parent_id: null, ...extra })
const model = (call: string | null, end: number, extra: Partial<TraceRecord> = {}): TraceRecord =>
  ({ kind: 'model', call_id: call, time: at(end), seconds: 1, cost_usd: 0.01, error: null, cached: false, ...extra })

const records = [
  model('a', 4), model('a', 3), model('b', 9, { cached: true }), model('ghost', 5), model(null, 6),
  tool('b', 10, 4, { parent_id: 'a' }), tool('a', 12, 12), tool('c', 13, 0.5),
]
const steps = { extract: { run: { log_id: 'a' } }, interfaces: { run: { log_id: 'c' } } } as unknown as RunData['steps']
const { rows, orphans } = traceRows(records, steps)
assert.deepEqual(rows.map(r => r.record.run_id), ['a', 'b', 'c'], 'tool calls in start order')
assert.deepEqual(rows.map(r => r.start), [0, 6, 12.5])
assert.deepEqual(rows.map(r => r.step), ['extract', null, 'interfaces'], 'linked to the saved output by run.log_id')
assert.deepEqual(rows.map(r => r.depth), [0, 1, 0], 'a tool called inside another is nested')
assert.deepEqual(rows[0].models.map(m => m.time), [at(3), at(4)], 'model calls in time order')
assert.equal(rows[1].models.length, 1)
assert.equal(orphans.length, 2, 'unlinked model calls are reported, not dropped')
assert.deepEqual(traceRows([], {}).rows, [])
console.log('Trace checks passed: order, nesting, output links, model calls and unlinked calls.')
