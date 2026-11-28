import ConnectionMap from './ConnectionMap'
import {
  bidMatrix, fileName, interfaceKey, label, latestInterfaces, number, openItems, packages,
  projectFinding, runCost, signed, stepError, toolSteps, verdicts,
} from './derive'
import type { MapResult, OpenItem } from './derive'
import { href } from './router'
import type { DateRun, ExtractResult, LevelResult, PackageRecord, Reverify, RunData } from './types'
import { Fact } from './components/layout'
import { PageHeader } from './components/page-header'
import { EmptyState, ErrorState } from './components/states'
import { StatusBadge } from './components/status'
import { statuses } from './lib/status'
import { Button } from './components/ui/button'
import { Card, CardHeader } from './components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from './components/ui/table'
import { cn } from './lib/utils'

function itemTarget(run: string, item: OpenItem) {
  if (item.requirement && item.step) return href(run, 'compliance', { step: item.step, req: item.requirement })
  if (item.key.startsWith('interface:')) return href(run, 'interfaces', { interface: item.key.slice(10) })
  if (item.key.startsWith('dates:')) return href(run, 'schedule')
  return href(run, 'needs', { item: item.key })
}

function NeedsPreview({ run }: { run: RunData }) {
  const items = openItems(run)
  return <Card>
    <CardHeader title="Needs a person" meta={`${items.length} open`} />
    {items.length ? <ul>
      {items.slice(0, 5).map(item => <li key={item.key} className="border-b border-rule last:border-0">
        <a className="grid gap-1 py-3 hover:underline" href={itemTarget(run.id, item)}>
          <p>{item.title}</p>
          <p className="text-xs text-muted-foreground">{item.where} · {item.tool}</p>
        </a>
      </li>)}
    </ul> : <EmptyState>No open human checks.</EmptyState>}
    <Button asChild variant="link" className="mt-3"><a href={href(run.id, 'needs')}>View all {items.length}</a></Button>
  </Card>
}

function PackageState({ run, rows }: { run: string; rows: MapResult[] }) {
  const row = rows.find(item => item.state === 'INVESTIGATE')
    ?? rows.find(item => item.state === 'INDETERMINATE') ?? rows[0]
  if (!row) return <span className="text-muted-foreground">—</span>
  return <a href={href(run, 'interfaces', { interface: interfaceKey(row) })}><StatusBadge value={row.state} /></a>
}

function PackageRow({ run, row, interfaces, retry }: {
  run: string
  row: ReturnType<typeof packages>[number]
  interfaces: MapResult[]
  retry: () => void
}) {
  if (row.data.error) return <TableRow><TableCell colSpan={9}>
    <ErrorState error={row.data.error} retry={retry} />
  </TableCell></TableRow>
  const target = href(run, 'compliance', { pkg: row.name, step: row.step })
  const related = interfaces.filter(item => item.from_package === row.name || item.to_package === row.name)
  return <TableRow
    data-package={row.name}
    className="cursor-pointer hover:bg-accent"
    onClick={event => { if (!(event.target as HTMLElement).closest('a')) window.location.hash = target }}
  >
    <TableCell><a className="font-medium hover:underline" href={target}>{row.name}</a></TableCell>
    <TableCell data-label="Type">{row.type === 'ats' ? label(row.type) : row.type}</TableCell>
    <TableCell data-label="Supplier document" className="max-w-64 [overflow-wrap:anywhere]">
      {/* Break long file names only after underscores, never mid-word. */}
      <span className="text-xs">{fileName(row.doc).split('_').map((part, index) => <span key={index}>{index > 0 && <>_<wbr /></>}{part}</span>)}</span>
      {row.replaces && <p className="text-xs text-muted-foreground">replaces {row.replaces}</p>}
    </TableCell>
    <TableCell className="text-right" data-label="Requirements">{row.requirements}</TableCell>
    {verdicts.map(verdict => <TableCell
      key={verdict}
      data-label={statuses[verdict].label}
      className={cn('text-right', !row.counts[verdict] && 'text-muted-foreground', verdict === 'deviates' && row.counts[verdict] > 0 && 'text-negative')}
    >{row.counts[verdict]}</TableCell>)}
    <TableCell data-label="Interfaces"><PackageState run={run} rows={related} /></TableCell>
  </TableRow>
}

function Packages({ run, retry }: { run: RunData; retry: () => void }) {
  const rows = packages(run)
  const interfaces = latestInterfaces(run)
  const { bidders, packageNames } = bidMatrix(run)
  const award = (run.steps.level as LevelResult | undefined)?.award
  const decision = award?.state === 'recommend' ? `recommend ${award.bidder}` : 'award needs a person'
  return <Card>
    <CardHeader title="Packages" meta={`${rows.length} packages`} />
    {!rows.length ? <EmptyState>No supplier documents in this run.</EmptyState> : <Table aria-label="Packages">
      <TableHeader><TableRow>
        <TableHead>Package</TableHead>
        <TableHead>Type</TableHead>
        <TableHead>Supplier document</TableHead>
        <TableHead className="text-right">Requirements</TableHead>
        {verdicts.map(verdict => <TableHead
          key={verdict}
          className="whitespace-nowrap text-right"
          title={statuses[verdict].label}
        >{verdict === 'needs_human' ? 'Needs person' : statuses[verdict].label}</TableHead>)}
        <TableHead>Interfaces</TableHead>
      </TableRow></TableHeader>
      <TableBody>{rows.map(row => <PackageRow
        key={row.step} run={run.id} row={row} interfaces={interfaces} retry={retry}
      />)}</TableBody>
    </Table>}
    {bidders.length > 0 && <Button asChild variant="link" className="mt-3 h-auto whitespace-normal text-left">
      <a href={href(run.id, 'bids')}>
        {bidders.length} bids{packageNames.length ? ` for ${packageNames.join(', ')}` : ''} · {decision} →
      </a>
    </Button>}
  </Card>
}

function RunFacts({ run, retry }: { run: RunData; retry: () => void }) {
  const extract = run.steps.extract as ExtractResult | undefined
  const dates = run.steps.dates as DateRun | undefined
  const auditError = stepError(run.steps.reverify)
  const audit = !auditError ? run.steps.reverify as Reverify | undefined : undefined
  return <Card aria-label="Run accounting" className="grid h-full grid-cols-1 gap-3 min-[640px]:grid-cols-2 min-[1100px]:grid-cols-5 min-[1100px]:gap-y-1 min-[1100px]:[&>*]:row-span-2 min-[1100px]:[&>*]:grid-rows-subgrid">
    <Fact label="Requirements extracted">
      {extract?.error ? <ErrorState error={extract.error} retry={retry} /> : <p>
        {extract?.coverage ? `${extract.coverage.accounted} of ${extract.coverage.units} text units accounted for` : '—'}
      </p>}
    </Fact>
    <Fact label="Run cost"><p>{runCost(run.summary, run.steps)}</p></Fact>
    <Fact label="Run time"><p>{number(run.summary.seconds)}{run.summary.seconds != null && ' seconds'}</p></Fact>
    <Fact label="Quotes re-found">
      <p className={cn(!audit && 'text-muted-foreground', audit && audit.found < audit.total && 'text-negative')}>
        {audit ? `${audit.found} of ${audit.total}` : 'not checked'}
      </p>
      {auditError && <ErrorState error={auditError} retry={retry} />}
    </Fact>
    <Fact label="Order dates">
      {dates?.error ? <ErrorState error={dates.error} retry={retry} /> : <OrderDates dates={dates} />}
    </Fact>
  </Card>
}

function OrderDates({ dates }: { dates?: DateRun }) {
  if (!dates?.results.length) return <p className="text-muted-foreground">No date results.</p>
  return <div className="grid gap-3">{dates.results.map(row => <div key={row.item}>
    <StatusBadge value={row.state} />
    <p>{row.item} · {signed(row.spare_days_min)} to {signed(row.spare_days_max)} spare days</p>
  </div>)}</div>
}

export default function Overview({ run, retry }: { run: RunData; retry: () => void }) {
  const interfaces = latestInterfaces(run)
  const records = toolSteps(run.steps).flatMap(([, step]) => 'package' in step && step.package ? [step.package] : [])
  const investigate = interfaces.find(row => row.state === 'INVESTIGATE')
  const error = stepError(run.steps.interfaces)
  return <>
    <PageHeader
      title="Overview"
      finding={projectFinding(run)}
      run={run}
      action={investigate && <Button asChild variant="primary">
        <a href={href(run.id, 'interfaces', { interface: interfaceKey(investigate) })}>Open study-update request</a>
      </Button>}
    />
    <div className="grid gap-3 min-[1100px]:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
      <Card className="min-[1100px]:col-start-1 min-[1100px]:row-start-1">
        <CardHeader title="Interface map" meta={<Button asChild variant="link" size="sm">
          <a href={href(run.id, 'interfaces')}>View interfaces</a>
        </Button>} />
        {error ? <ErrorState error={error} retry={retry} /> : <OverviewMap run={run} rows={interfaces} records={records} />}
      </Card>
      <div className="grid min-w-0 min-[1100px]:col-start-2 min-[1100px]:row-span-2 min-[1100px]:row-start-1"><NeedsPreview run={run} /></div>
      <div className="min-w-0 min-[1100px]:col-span-2 min-[1100px]:row-start-3"><Packages run={run} retry={retry} /></div>
      <div className="min-w-0 min-[1100px]:col-start-1 min-[1100px]:row-start-2"><RunFacts run={run} retry={retry} /></div>
    </div>
  </>
}

function OverviewMap({ run, rows, records }: { run: RunData; rows: MapResult[]; records: PackageRecord[] }) {
  if (!rows.length) return <EmptyState>No interface results in this run.</EmptyState>
  return <ConnectionMap
    compact rows={rows} records={records}
    select={key => { window.location.hash = href(run.id, 'interfaces', { interface: key }) }}
  />
}
