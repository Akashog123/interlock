import { useCallback, useRef, useState } from 'react'
import { getMcp, getRecentTrace, getTrace } from './api'
import { number, traceRows, usd } from './derive'
import type { TraceRow } from './derive'
import type { McpInfo, RunData, TraceRecord } from './types'
import { useResource } from './useResource'
import { EmptyState, ErrorState, Loading } from './components/states'
import { Badge } from './components/ui/badge'
import { Button } from './components/ui/button'
import { Card, CardHeader } from './components/ui/card'
import { cn } from './lib/utils'

const clock = (ms: number) => new Date(ms).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
const short = (hash?: string | null) => hash ? hash.slice(0, 10) : '—'
const tokens = (records: TraceRecord[]) => records.reduce((sum, r) => [sum[0] + (r.input_tokens ?? 0), sum[1] + (r.output_tokens ?? 0)], [0, 0])
const live = (records: TraceRecord[]) => records.filter(r => !r.cached)
const cost = (records: TraceRecord[]) => !live(records).length ? 'replayed, no cost'
  : live(records).some(r => r.cost_known === false) ? 'unknown (price not set)' : usd(records.reduce((s, r) => s + r.cost_usd, 0))

function ModelCall({ record, origin }: { record: TraceRecord; origin: number }) {
  const at = (Date.parse(record.time) - origin) / 1000 - record.seconds
  return <li className="grid gap-x-4 gap-y-0.5 border-b border-rule py-2 text-xs last:border-0 sm:grid-cols-[5rem_minmax(0,1fr)_auto]">
    <span className="tabular-nums text-muted-foreground">+{number(Math.max(0, at))} s</span>
    <span className="[overflow-wrap:anywhere]">
      {record.model ?? 'no model'} · {record.cached ? 'replayed from a recorded answer: no request, no tokens, no cost'
        : `live · ${number(record.input_tokens ?? 0)} → ${number(record.output_tokens ?? 0)} tokens · ${number(record.seconds)} s · ${record.cost_known === false ? 'cost unknown' : usd(record.cost_usd)}`}
      {record.error && <span className="text-negative"> · {record.error}</span>}
    </span>
    <span className="font-mono text-muted-foreground" title="SHA-256 of the prompt; the prompt itself is not stored">prompt {short(record.prompt_hash)}</span>
  </li>
}

function ToolCall({ row, origin, recent }: { row: TraceRow; origin: number; recent?: boolean }) {
  const { record, models } = row
  const [input, output] = tokens(models)
  const cached = models.filter(m => m.cached).length
  return <li className="border-b border-rule last:border-0">
    <details className="group">
      <summary className="grid cursor-pointer list-none grid-cols-[4.5rem_minmax(0,1fr)] gap-x-4 gap-y-1 py-2.5 text-sm min-[900px]:grid-cols-[4.5rem_minmax(0,1.4fr)_minmax(0,1fr)_5rem_9rem_7rem]">
        <span className="tabular-nums text-muted-foreground">{recent ? clock(origin + row.start * 1000) : `+${number(row.start)} s`}</span>
        <span className="flex min-w-0 items-center gap-2" style={{ paddingLeft: `${row.depth}rem` }}>
          <span aria-hidden="true" className="text-muted-foreground transition-transform group-open:rotate-90">›</span>
          <span className="truncate font-mono text-xs">{record.tool}</span>
          {record.error && <Badge tone="negative">error</Badge>}
        </span>
        <span className="col-start-2 truncate text-xs text-muted-foreground min-[900px]:col-start-auto" title={row.step ?? undefined}>{row.step ? `${row.step}.json` : recent ? 'returned to the caller' : 'no saved output'}</span>
        <span className="col-start-2 tabular-nums text-xs min-[900px]:col-start-auto min-[900px]:text-right">{number(record.seconds)} s</span>
        <span className="col-start-2 text-xs min-[900px]:col-start-auto min-[900px]:text-right">
          {models.length ? `${models.length} model call${models.length === 1 ? '' : 's'}${cached ? ` (${cached === models.length ? 'all' : cached} replayed)` : ''}` : 'code only'}
        </span>
        <span className="col-start-2 tabular-nums text-xs min-[900px]:col-start-auto min-[900px]:text-right">{models.length ? cost(models) : '—'}</span>
      </summary>
      <div className="grid gap-2 pb-3 pl-[5.5rem] max-[900px]:pl-0">
        {record.error && <p className="text-xs text-negative">{record.error}</p>}
        {models.length ? <>
          {live(models).length > 0 && <p className="text-xs text-muted-foreground">{number(input)} input and {number(output)} output tokens</p>}
          <ul>{models.map((m, i) => <ModelCall key={i} record={m} origin={origin} />)}</ul>
        </> : <p className="text-xs text-muted-foreground">Computed in code; no model was asked.</p>}
        <p className="font-mono text-[11px] text-muted-foreground [overflow-wrap:anywhere]">
          call {record.run_id}{record.parent_id ? ` · inside ${record.parent_id}` : ''} · input {short(record.input_sha256)} · output {short(record.output_sha256)}
        </p>
      </div>
    </details>
  </li>
}

export function Trace({ run }: { run: RunData }) {
  const trace = useResource(run.id, getTrace)
  return <TraceCard title="Trace" trace={trace} steps={run.steps}
    empty="This run was saved before tracing existed, or wrote no trace. Run the project again to record one." />
}

/** Calls made outside a project run (an agent over MCP, the CLI) are otherwise invisible here. */
export function RecentCalls() {
  const trace = useResource('recent-calls', getRecentTrace)
  return <TraceCard title="Recent MCP calls" trace={trace} steps={{}} recent
    empty="No tool calls logged on this machine yet. Calls from Amber, Claude Desktop or the CLI appear here." />
}

export function TraceCard({ title, trace, steps, empty, recent }: {
  title: string; trace: ReturnType<typeof useResource<{ records: TraceRecord[]; available: boolean }>>
  steps: RunData['steps']; empty: string; recent?: boolean
}) {
  if (!trace.result) return <Card><CardHeader title={title} /><Loading rows={3} /></Card>
  if (!trace.result.data) return <Card><CardHeader title={title} /><ErrorState error={trace.result.error} retry={trace.retry} /></Card>
  const { records, available } = trace.result.data
  if (!available || !records.length) return <Card><CardHeader title={title} /><EmptyState>{empty}</EmptyState></Card>
  const { rows, orphans, origin } = traceRows(records, steps)
  const models = records.filter(r => r.kind === 'model')
  const [input, output] = tokens(models)
  const cached = models.filter(m => m.cached).length
  return <Card className="grid gap-3">
    <CardHeader title={title} className="mb-0" meta={<span>
      {rows.length} tool calls · {models.length} model calls{cached ? ` (${cached} replayed)` : ''}
      {live(models).length ? ` · ${number(input)} → ${number(output)} tokens` : ''} · {cost(models)}
    </span>} />
    <ul aria-label="Tool calls in order">{(recent ? [...rows].reverse() : rows).map(row =>
      <ToolCall key={row.record.run_id} row={row} origin={origin} recent={recent} />)}</ul>
    {orphans.length > 0 && <p role="status" className="text-xs text-negative">
      {orphans.length} model call{orphans.length === 1 ? ' is' : 's are'} not linked to a tool call in this trace.
    </p>}
    <p className="text-xs text-muted-foreground">
      {recent ? <>The latest {rows.length} tool calls on this machine, newest first, from <code>logs/calls.jsonl</code> and <code>logs/llm.jsonl</code>.</>
        : <>Each call id matches <code>run.log_id</code> in that step's JSON and the line in <code>logs/calls.jsonl</code>.</>} The trace keeps hashes,
      tokens, time and cost only: no prompts and no document text.
    </p>
  </Card>
}

function CopyBlock({ label, text }: { label: string; text: string }) {
  const [state, setState] = useState('')
  const block = useRef<HTMLPreElement>(null)
  const copy = useCallback(async () => {
    try { await navigator.clipboard.writeText(text); setState('Copied') } catch {
      // Clipboard blocked (embedded browser, no permission): select it so Ctrl+C is all that is left.
      const selection = window.getSelection()
      if (block.current && selection) { selection.selectAllChildren(block.current); setState('Selected: press Ctrl+C') }
      else setState('Select the text and copy it')
    }
  }, [text])
  return <div className="grid gap-1.5">
    <div className="flex items-center justify-between gap-3">
      <h3>{label}</h3>
      <span className="flex items-center gap-2 text-xs text-muted-foreground"><span role="status">{state}</span>
        <Button size="sm" onClick={() => { void copy() }}>Copy</Button></span>
    </div>
    <pre ref={block} className="overflow-x-auto rounded-md bg-muted p-3 text-xs"><code>{text}</code></pre>
  </div>
}

/** How to connect. Inside Docker the stdio path would be the container's, so HTTP through compose leads. */
export function McpBlocks({ info }: { info: McpInfo }) {
  const http = <CopyBlock label={info.mode === 'container' ? 'Streamable HTTP (Docker)' : 'Streamable HTTP'}
    text={`${info.http.command}\n# then connect the client to ${info.http.url}`} />
  if (info.mode === 'container') return <>
    <p className="text-sm text-muted-foreground">This UI runs in Docker. Start the MCP server with compose, then point Amber, Claude Desktop or any MCP client at the URL; it calls the same tools this screen shows.</p>
    {http}
    <CopyBlock label="stdio, from a local clone (replace /path/to/interlock)" text={JSON.stringify(info.stdio, null, 2)} />
  </>
  return <>
    <p className="text-sm text-muted-foreground">Amber, Claude Desktop or any MCP client calls the same tools this screen shows. Paste this into the client's MCP settings; it starts the server from this checkout over stdio.</p>
    <CopyBlock label="stdio (Claude Desktop, Amber)" text={JSON.stringify(info.stdio, null, 2)} />
    {http}
  </>
}

export function McpConnect() {
  const mcp = useResource('mcp', getMcp)
  if (!mcp.result) return <Card><CardHeader title="Connect over MCP" /><Loading rows={3} /></Card>
  if (!mcp.result.data) return <Card><CardHeader title="Connect over MCP" /><ErrorState error={mcp.result.error} retry={mcp.retry} /></Card>
  const info = mcp.result.data
  return <Card className="grid gap-4">
    <CardHeader title="Connect over MCP" className="mb-0" meta={<span>{info.tools.length} tools, each returns structured JSON</span>} />
    <McpBlocks info={info} />
    <div className="grid gap-2">
      <h3>Tools</h3>
      <ul className="grid gap-0">{info.tools.map(tool => <li key={tool.name} className="grid gap-1 border-b border-rule py-2.5 last:border-0 min-[900px]:grid-cols-[14rem_minmax(0,1fr)] min-[900px]:gap-4">
        <span className="font-mono text-xs">{tool.name}</span>
        <div className="grid gap-1.5">
          <p className="text-sm">{tool.summary}</p>
          <p className="flex flex-wrap gap-1.5">{tool.inputs.map(input => <span key={input.name}
            className={cn('rounded border border-input px-1.5 py-0.5 font-mono text-[11px]', !input.required && 'text-muted-foreground')}
            title={input.required ? 'required' : 'optional'}>{input.name}{input.required ? '' : '?'}: {input.type}</span>)}</p>
        </div>
      </li>)}</ul>
      <p className="text-xs text-muted-foreground">A trailing ? marks an optional input. Each tool's full input and output schema is listed to the client by the server itself.</p>
    </div>
  </Card>
}
