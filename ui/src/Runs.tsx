import { useEffect, useRef, useState } from 'react'
import { getConfig, getRun, getRuns, pollRun, startDemo } from './api'
import {
  demoName, elapsed, errorCount, fileName, number, projectName, runCost,
  runIssues, runNotes, stepError, toolUsage, updatedWords, usd,
} from './derive'
import { href, newProjectHref } from './router'
import { McpConnect, RecentCalls, Trace } from './Trace'
import type { ExtractResult, Reverify, RunData, SavedRun, Scorecard, ScoreMetric } from './types'
import { useResource } from './useResource'
import { Fact } from './components/layout'
import { PageHeader } from './components/page-header'
import { EmptyState, ErrorState, Loading } from './components/states'
import { Badge } from './components/ui/badge'
import { Button } from './components/ui/button'
import { Card, CardHeader } from './components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from './components/ui/table'

/** The list endpoint omits cache hits; inspect saved steps before calling zero cost a replay. */
export function SavedRow({ row, run, choose }: { row: SavedRun; run: RunData; choose: () => void }) {
  const resource = useResource(row.id === run.id || row.running ? '' : row.id, getRun)
  const detail = row.id === run.id ? run : resource.result?.data
  const summary = detail?.summary ?? row
  const errors = errorCount(summary, detail?.steps)
  let cost = 'Checking recorded answers…'
  if (resource.result?.error) cost = 'Cost unavailable · replay status unavailable'
  if (detail || row.cost_usd !== 0) cost = runCost(summary, detail?.steps)
  return <TableRow data-selected={row.id === run.id} className="cursor-pointer hover:bg-accent" onClick={event => {
    if (!(event.target as HTMLElement).closest('a,button')) choose()
  }}>
    <TableCell>{projectName(summary, (detail?.steps.extract as ExtractResult | undefined)?.doc)}</TableCell>
    <TableCell data-label="Run id">
      <Button variant="link" className="h-auto whitespace-normal text-left font-mono [overflow-wrap:anywhere]" onClick={choose}>
        {row.id}
      </Button>
      {row.id === run.id && <span className="text-xs text-muted-foreground"> · Open</span>}
      {row.running && <span className="text-xs text-muted-foreground"> · Running…</span>}
    </TableCell>
    <TableCell data-label="Updated">{updatedWords(row.updated)}</TableCell>
    <TableCell className="text-right" data-label="Cost">{cost}</TableCell>
    <TableCell className="text-right" data-label="Time (s)">{number(row.seconds)}</TableCell>
    <TableCell className={errors ? 'text-right text-negative' : 'text-right'} data-label="Steps with errors">{errors}</TableCell>
  </TableRow>
}

const percent = (value: number | null) => value === null ? 'not run' : `${number(value * 100)}%`
function scoreValue(metric: ScoreMetric): string {
  if (metric.id === 'B2') return 'see per-tool table'
  if (metric.value === null) return 'not run'
  // A fraction only when its target is a percentage; A4 counts dangerous errors.
  if (typeof metric.value === 'number') return metric.target.includes('%') ? percent(metric.value) : number(metric.value)
  if (typeof metric.value === 'string') return metric.value
  return Object.entries(metric.value).map(([key, value]) => `${key} ${percent(value as number)}`).join(' · ')
}

function QuoteAudit({ audit, error, retry }: { audit?: Reverify; error: string | null; retry: () => void }) {
  if (error) return <ErrorState error={error} retry={retry} />
  if (!audit) return <p className="text-muted-foreground">Not re-verified: this run was saved before the check existed.</p>
  return <div className="grid gap-3">
    <p data-quote-audit className={`text-base font-semibold${audit.found < audit.total ? ' text-negative' : ''}`}>
      {audit.found} of {audit.total} quotes re-found on their pages
    </p>
    <p className="text-muted-foreground">Every quote in this run was searched again on its cited page, without the model.</p>
    {audit.failures.length > 0 && <>
      <p>Quote checks to review: <span className="text-negative">{audit.failures.length}</span></p>
      <Table aria-label="Quote checks to review">
        <TableHeader><TableRow><TableHead>File</TableHead><TableHead className="text-right">Page</TableHead>
          <TableHead>Reason</TableHead></TableRow></TableHeader>
        <TableBody>{audit.failures.map((row, index) => <TableRow key={index}>
          <TableCell className="font-mono [overflow-wrap:anywhere]">{fileName(row.file)}</TableCell>
          <TableCell className={row.page == null ? 'text-right text-muted-foreground' : 'text-right'} data-label="Page">
            {number(row.page)}
          </TableCell>
          <TableCell data-label="Reason" className="[overflow-wrap:anywhere]">{row.reason}</TableCell>
        </TableRow>)}</TableBody>
      </Table>
    </>}
  </div>
}

function ScoreStatus({ status }: { status: ScoreMetric['status'] }) {
  if (status === 'not run') return <span data-score-status={status} className="text-muted-foreground">not run</span>
  return <Badge data-score-status={status} tone={status === 'FAIL' ? 'negative' : 'neutral'}>{status}</Badge>
}

function Scores({ card, error, retry }: { card?: Scorecard; error: string | null; retry: () => void }) {
  if (error) return <ErrorState error={error} retry={retry} />
  if (!card) return <p className="text-muted-foreground">No labelled set for this project: accuracy is not measured on this run.</p>
  return <div className="grid gap-3">
    <h3 className="text-base font-semibold">Scored against {card.set}</h3>
    {card.synthetic && <p className="text-muted-foreground">
      Labels generated with our sample documents and checked by hand; real-document sets are scored separately.
    </p>}
    <Table aria-label="Scorecard">
      <TableHeader><TableRow><TableHead>ID</TableHead><TableHead>Outcome</TableHead>
        <TableHead className="text-right">Value</TableHead><TableHead>Target</TableHead><TableHead>Status</TableHead>
      </TableRow></TableHeader>
      <TableBody>{Object.values(card.metrics).map(metric => <TableRow key={metric.id}>
        <TableCell className="font-mono">{metric.id}</TableCell>
        <TableCell data-label="Outcome">{metric.outcome}
          {metric.reason && <p className="text-xs text-muted-foreground">{metric.reason}</p>}
        </TableCell>
        <TableCell className={metric.value === null ? 'text-right text-muted-foreground' : 'text-right'} data-label="Value">
          {scoreValue(metric)}
        </TableCell>
        <TableCell data-label="Target">{metric.target}</TableCell>
        <TableCell data-label="Status"><ScoreStatus status={metric.status} /></TableCell>
      </TableRow>)}</TableBody>
    </Table>
    <h3>Reliability buckets</h3>
    {card.reliability?.uncalibrated && <p className="text-xs text-muted-foreground">
      Uncalibrated: {card.reliability.count} labelled findings (under 100), so confidence is not yet checked against accuracy.
    </p>}
    <Table aria-label="Reliability buckets">
      <TableHeader><TableRow><TableHead>Confidence band</TableHead><TableHead className="text-right">Count</TableHead>
        <TableHead className="text-right">Accuracy</TableHead><TableHead className="text-right">Mean confidence</TableHead>
      </TableRow></TableHeader>
      <TableBody>{card.reliability?.buckets.length ? card.reliability.buckets.map(bucket => <TableRow key={bucket.band}>
        <TableCell>{bucket.band}</TableCell><TableCell className="text-right" data-label="Count">{bucket.count}</TableCell>
        <TableCell className={bucket.count ? 'text-right' : 'text-right text-muted-foreground'} data-label="Accuracy">
          {percent(bucket.count ? bucket.accuracy : null)}
        </TableCell>
        <TableCell className={bucket.count ? 'text-right' : 'text-right text-muted-foreground'} data-label="Mean confidence">
          {percent(bucket.count ? bucket.mean_confidence : null)}
        </TableCell>
      </TableRow>) : <TableRow><TableCell colSpan={4} className="text-muted-foreground">not run</TableCell></TableRow>}</TableBody>
    </Table>
  </div>
}

/** Proof stays local to the open run and never adds requests to saved rows. */
function Proof({ run, retry }: { run: RunData; retry: () => void }) {
  return <section className="grid gap-3" aria-label="Proof">
    <h2>Proof</h2>
    <QuoteAudit audit={run.steps.reverify as Reverify | undefined} error={stepError(run.steps.reverify)} retry={retry} />
    <Scores card={run.steps.scorecard as Scorecard | undefined} error={stepError(run.steps.scorecard)} retry={retry} />
  </section>
}

function Tools({ run }: { run: RunData }) {
  const tools = toolUsage(run)
  if (!tools.length) return <EmptyState>No tool-call accounting was saved.</EmptyState>
  return <div className="grid gap-3"><h3>Per-tool usage</h3><Table aria-label="Per-tool usage">
    <TableHeader><TableRow><TableHead>Tool</TableHead><TableHead className="text-right">Calls</TableHead>
      <TableHead className="text-right">Cost</TableHead><TableHead className="text-right">Seconds</TableHead>
    </TableRow></TableHeader>
    <TableBody>{tools.map(row => <TableRow key={row.tool}>
      <TableCell className="font-mono text-xs">{row.tool}</TableCell><TableCell className="text-right" data-label="Calls">{row.calls}</TableCell>
      <TableCell className="text-right" data-label="Cost">{!row.costKnown ? 'unknown (price not set)'
        : `${usd(row.cost)}${row.cached && !row.cost ? ' (cached)' : !row.model ? ' (code only)' : ''}`}</TableCell>
      <TableCell className="text-right tabular-nums" data-label="Seconds">{row.seconds == null ? '—' : row.seconds.toFixed(2)}</TableCell>
    </TableRow>)}</TableBody>
  </Table></div>
}

function Notes({ run }: { run: RunData }) {
  const notes = runNotes(run)
  const issues = runIssues(run)
  return <>
    <Card className="grid gap-3">
      <CardHeader title="Run notes" className="mb-0" />
      {notes.length ? notes.map(group => <details className="border-b border-rule pb-3 last:border-0" key={group.step}>
        <summary className="[overflow-wrap:anywhere]">{group.step} ({group.notes.length})</summary>
        <ul className="mt-3 list-disc space-y-1 pl-4 [overflow-wrap:anywhere]">{group.notes.map((note, index) => <li key={index}>{note}</li>)}</ul>
      </details>) : <EmptyState>No run notes recorded.</EmptyState>}
    </Card>
    <Card className="grid gap-3">
      <CardHeader title="Errors and skipped steps" className="mb-0" />
      {run.summary.error && <p className="text-muted-foreground">{run.summary.error}</p>}
      {issues.length ? <ul className="list-disc space-y-3 pl-4 [overflow-wrap:anywhere]">{issues.map(row => <li key={row.step}>
        <span>{row.step}</span><p className="text-xs text-muted-foreground">{row.reason}</p>
      </li>)}</ul> : <EmptyState>No errors or skipped steps recorded.</EmptyState>}
    </Card>
  </>
}

export default function Runs({ run, opened, retry }: { run: RunData; opened: (id: string) => void; retry: () => void }) {
  const runs = useResource('runs', getRuns)
  const config = useResource('config', getConfig)
  const [job, setJob] = useState<{ id: string; started: number } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [pollError, setPollError] = useState('')
  const [pollVersion, setPollVersion] = useState(0)
  const [seconds, setSeconds] = useState(0)
  const pending = useRef(false)
  useEffect(() => {
    if (!job) return
    const tick = setInterval(() => setSeconds((Date.now() - job.started) / 1000), 1000)
    const stop = pollRun(job.id, status => {
      setPollError('')
      if (status.state !== 'running') { setJob(null); opened(job.id) }
    }, setPollError)
    return () => { stop(); clearInterval(tick) }
  }, [job, opened, pollVersion])
  const start = async () => {
    if (pending.current || job) return
    pending.current = true
    setBusy(true)
    setError('')
    const result = await startDemo(demoName())
    pending.current = false
    setBusy(false)
    if (result.error) setError(result.error)
    else if (result.data) {
      setPollError('')
      setSeconds(0)
      setJob({ id: result.data.id, started: Date.now() })
    }
  }
  let saved = <Loading />
  if (runs.result?.error) saved = <ErrorState error={runs.result.error} retry={runs.retry} />
  if (runs.result?.data) saved = <EmptyState>No saved runs.</EmptyState>
  if (runs.result?.data?.length) saved = <Table aria-label="Saved runs">
    <TableHeader><TableRow><TableHead>Project</TableHead><TableHead>Run id</TableHead><TableHead>Updated</TableHead>
      <TableHead className="text-right">Cost</TableHead><TableHead className="text-right">Time (s)</TableHead>
      <TableHead className="text-right">Steps with errors</TableHead>
    </TableRow></TableHeader>
    <TableBody>{runs.result.data.map(row => <SavedRow key={row.id} row={row} run={run} choose={() => {
      if (row.running) { setPollError(''); setJob({ id: row.id, started: Date.now() }) }
      else window.location.hash = href(row.id, 'runs')
    }} />)}</TableBody>
  </Table>
  let model = 'Checking model…'
  if (config.result && !config.result.data) model = 'Model configuration unavailable.'
  if (config.result?.data) {
    model = 'Replay · no model'
    if (!config.result.data.offline && config.result.data.key_set) model = `${config.result.data.model ?? 'Model unavailable'} · key set`
  }
  const extract = run.steps.extract as ExtractResult | undefined
  return <>
    <PageHeader title="Runs" run={run} />
    <div className="grid gap-3">
      <Card className="grid gap-3">
        <CardHeader title="Saved runs" className="mb-0" meta={<>
          <Button variant="secondary" asChild><a href={newProjectHref}>New project</a></Button>
          <Button variant="secondary" disabled={busy || !!job}
            onClick={() => { void start() }}>{busy ? 'Starting…' : 'Run demo again'}</Button>
        </>} />
        {error && <ErrorState error={error} retry={() => { void start() }} />}
        {job && <div className="grid gap-3">
          <p role="status">Running… {elapsed(seconds)} <span className="font-mono text-xs text-muted-foreground">{job.id}</span></p>
          {pollError && <ErrorState error={pollError} retry={() => { setPollError(''); setPollVersion(value => value + 1) }} />}
        </div>}
        {saved}
      </Card>
      <Card className="grid gap-3">
        <CardHeader className="mb-0" title={<span className="[overflow-wrap:anywhere]">
          Open run · {projectName(run.summary, extract?.doc)} · <span className="font-mono">{run.id}</span>
        </span>} />
        <div className="grid gap-3 rounded-md bg-muted p-3 min-[640px]:grid-cols-2 min-[1100px]:grid-cols-4">
          <Fact label="Cost">{runCost(run.summary, run.steps)}</Fact>
          <Fact label="Time">{run.summary.seconds == null ? 'not recorded' : `${number(run.summary.seconds)} seconds`}</Fact>
          <Fact label="Coverage">{extract?.coverage
            ? `${extract.coverage.accounted} of ${extract.coverage.units} text units accounted for`
            : 'Extraction coverage unavailable.'}</Fact>
          <Fact label="Model">{model}</Fact>
        </div>
        {config.result?.error && <ErrorState error={config.result.error} retry={config.retry} />}
        <Proof run={run} retry={retry} />
        <Tools run={run} />
      </Card>
      <Trace run={run} />
      <Notes run={run} />
      <RecentCalls />
      <McpConnect />
    </div>
  </>
}
