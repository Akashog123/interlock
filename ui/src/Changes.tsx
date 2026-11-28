import { useState } from 'react'
import type { DiffWord } from './derive'
import { changeClassLabel, interfaceKey, interfaceValue, label, number, revisions, signed, stepError, wordDiff } from './derive'
import { href } from './router'
import type { Change, DateRun, ExtractResult, Repoint, RunData } from './types'
import { PageHeader } from './components/page-header'
import { EmptyState, ErrorState } from './components/states'
import { Confidence, StatusBadge, StatusLegend } from './components/status'
import { Badge } from './components/ui/badge'
import { Button } from './components/ui/button'
import { Card, CardHeader } from './components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from './components/ui/table'

function ChangeWords({ change }: { change: Change }) {
  // Consecutive words of one kind read as one continuous mark, not a word-by-word stutter.
  const runs: { kind: DiffWord['kind']; text: string }[] = []
  for (const part of wordDiff(change)) {
    const last = runs.at(-1)
    if (last?.kind === part.kind) last.text += ` ${part.text}`
    else runs.push({ ...part })
  }
  return <p>{runs.map((part, index) => {
    let content = <span>{part.text}</span>
    if (part.kind === 'removed') content = <del>{part.text}</del>
    if (part.kind === 'added') content = <ins>{part.text}</ins>
    return <span key={index}>{index > 0 && ' '}{content}</span>
  })}</p>
}

function RepointStatus({ status }: { status: Repoint['status'] }) {
  if (status === 'stale') return <Badge tone="warning">stale</Badge>
  if (status === 'removed') return <Badge tone="negative">removed</Badge>
  if (status === 'moved') return <Badge>moved</Badge>
  return <span className={status === 'unchanged' ? 'text-muted-foreground' : ''}>{status}</span>
}

function Repoints({ rows, names }: { rows: Repoint[]; names: Map<string, string> }) {
  const [unchanged, setUnchanged] = useState(false)
  const hidden = rows.filter(row => row.status === 'unchanged').length
  const visible = rows.filter(row => unchanged || row.status !== 'unchanged')
  return <div className="grid gap-3">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h3>Re-pointed findings and requirements</h3>
      <Button variant="link" size="sm" aria-pressed={unchanged} onClick={() => setUnchanged(value => !value)}>
        {unchanged ? `Hide unchanged (${hidden})` : `Show unchanged (${hidden})`}
      </Button>
    </div>
    {visible.length ? <Table aria-label="Re-pointed findings and requirements">
      <TableHeader><TableRow>
        <TableHead>Id</TableHead><TableHead className="text-right">Old page</TableHead>
        <TableHead className="text-right">New page</TableHead><TableHead>Status</TableHead><TableHead>Confidence</TableHead>
      </TableRow></TableHeader>
      <TableBody>{visible.map(row => <TableRow key={row.id}>
        <TableCell><span className="font-mono">{row.id}</span>{names.has(row.id) && ` ${names.get(row.id)}`}</TableCell>
        <TableCell className="text-right" data-label="Old page">{row.old_page}</TableCell>
        <TableCell className="text-right" data-label="New page">
          <span className={row.new_page == null ? 'text-muted-foreground' : ''}>{number(row.new_page)}</span>
        </TableCell>
        <TableCell data-label="Status"><RepointStatus status={row.status} /></TableCell>
        <TableCell data-label="Confidence"><Confidence value={row.confidence} /></TableCell>
      </TableRow>)}</TableBody>
    </Table> : <EmptyState>No moved, stale or removed findings.</EmptyState>}
  </div>
}

function Revision({ run, revision, retry }: {
  run: RunData; revision: ReturnType<typeof revisions>[number]; retry: () => void
}) {
  const [expanded, setExpanded] = useState(false)
  const data = revision.data
  const handoff = data.addendum_like || !data.same_document
  const names = new Map(((run.steps.extract as ExtractResult | undefined)?.requirements ?? []).map(row => [row.id, label(row.parameter)]))
  let content = <>
    {(!revision.old || !revision.new) && <p className="text-xs text-muted-foreground">
      Needs a person: revision source file names were not saved with this run.
    </p>}
    <div className="grid gap-3">
      <h3>Changes</h3>
      {!data.changes.length ? <EmptyState>No text changes recorded.</EmptyState> : <ul>
        {data.changes.slice(0, expanded ? undefined : 6).map((change, index) => <li key={index}
          className="grid gap-2 border-b border-rule py-3 first:pt-0 last:border-0">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <Badge>{changeClassLabel(change)}</Badge>
            <span className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">{!change.old ? `Added · page ${change.new?.page ?? '—'}`
              : !change.new ? `Removed · page ${change.old.page}` : `page ${change.old.page} → ${change.new.page}`}
              <Confidence value={change.confidence} /></span>
          </div>
          <ChangeWords change={change} />
        </li>)}
      </ul>}
      {data.changes.length > 6 && <Button variant="link" size="sm" className="justify-self-start"
        onClick={() => setExpanded(value => !value)}>{expanded ? 'Show fewer' : `View all ${data.changes.length} changes`}</Button>}
    </div>
    <Repoints rows={data.repointed ?? []} names={names} />
    <div className="grid gap-3">
      <h3>Screens re-run</h3>
      {!data.rerun.length ? <p className="text-xs text-muted-foreground">No screens re-run for this revision.</p> : <ul>
        {data.rerun.map(row => {
          const verified = row.inputs.every(input => input.cite.verified)
          return <li key={interfaceKey(row)} className="border-b border-rule py-3 first:pt-0 last:border-0">
            <a className="flex flex-wrap items-center justify-between gap-3 underline-offset-4 hover:underline"
              href={href(run.id, 'interfaces', { revision: revision.key, interface: interfaceKey(row) })}>
              <span>{label(row.rule)} · {row.from_package} → {row.to_package}</span>
              <span className="flex flex-wrap items-center gap-3">
                <StatusBadge value={verified ? row.state : 'INDETERMINATE'} />
                <span>{verified ? interfaceValue(row) : 'inputs missing'}</span>
              </span>
            </a>
          </li>
        })}
      </ul>}
      {data.untouched.length > 0 && <p className="text-xs text-muted-foreground">
        Unchanged: {data.untouched.map(key => `${label(key.split(':')[0])} ${key.split(':')[1]?.replace('->', ' → ') ?? ''}`).join(', ')}
      </p>}
    </div>
  </>
  if (handoff) content = <div className="grid gap-2 rounded-md border border-warning/30 bg-pill-warning p-3 text-pill-warning-ink"
    role="status">
    {data.needs_human.length ? data.needs_human.map(text => <p key={text}>{text}</p>)
      : <p>Needs a person: confirm these documents and the revision instructions before reviewing changes.</p>}
  </div>
  if (data.error) content = <ErrorState error={data.error} retry={retry} />
  return <Card aria-label="Revision" className="grid gap-3">
    <CardHeader title={<span className="[overflow-wrap:anywhere]">
      <span>{revision.old ?? 'Old document unavailable'}</span> →{' '}
      <span>{revision.new ?? 'New document unavailable'}</span>
    </span>} className="mb-0" />
    {!handoff && !data.error && <p className="text-xs text-muted-foreground">{revision.counts}</p>}
    {content}
  </Card>
}

function Dates({ dates, retry }: { dates?: DateRun; retry: () => void }) {
  const error = stepError(dates)
  return <Card className="grid gap-3">
    <CardHeader title="Date consequence" className="mb-0" />
    {error ? <ErrorState error={error} retry={retry} /> : <>
      {!dates?.results.length ? <EmptyState>No date consequences recorded.</EmptyState> : dates.results.map(row =>
        <article className="grid gap-2 border-b border-rule py-3 last:border-0" key={row.item}>
          <div className="flex flex-wrap items-center justify-between gap-3"><h3>{row.item}</h3>
            <span className="flex items-center gap-2"><Confidence value={row.confidence} /><StatusBadge value={row.state} /></span></div>
          <p>Order between <time dateTime={row.order_by_earliest}>{row.order_by_earliest}</time>
            {' and '}<time dateTime={row.order_by_latest}>{row.order_by_latest}</time></p>
          <p>{signed(row.spare_days_min)} to {signed(row.spare_days_max)} spare days</p>
          <details className="text-xs text-muted-foreground"><summary>Calculation</summary><p className="pt-2 [overflow-wrap:anywhere]">{row.calc}</p></details>
        </article>)}
      <StatusLegend values={['on_track', 'at_risk', 'past_order_by']} />
    </>}
  </Card>
}

export default function Changes({ run, retry }: { run: RunData; retry: () => void }) {
  const rows = revisions(run)
  return <>
    <PageHeader title="Changes" run={run} />
    <div className="grid gap-3">
      {rows.length ? rows.map(revision => <Revision key={revision.key} run={run} revision={revision} retry={retry} />)
        : <Card><EmptyState>No revisions recorded in this run.</EmptyState></Card>}
      <Dates dates={run.steps.dates as DateRun | undefined} retry={retry} />
    </div>
  </>
}
