// Owns schedule presentation.
import { spareDays } from '../domain/derive.ts'
import { dateStates } from '../lib/status.ts'
import { fileName, interfaceKey, label, interfaceValue, requiredOnSite, scheduleFindings, scheduleScreens, scheduleRows, stepError } from '../domain/derive.ts'
import { href } from '../state/router.ts'
import type { RunData } from '../domain/types.ts'
import { Fact } from '../components/layout.tsx'
import { PageHeader } from '../components/page-header.tsx'
import { EmptyState, ErrorState } from '../components/states.tsx'
import { Confidence, StatusBadge, StatusLegend } from '../components/status.tsx'
import { Card } from '../components/ui/card.tsx'

export default function Schedule({ run, onRetry }: { run: RunData; onRetry: () => void }) {
  const rows = scheduleRows(run)
  const error = stepError(run.steps.dates)
  return <>
    <PageHeader title="Schedule" finding="Which item holds the project up, and what do we do now?" run={run} />
    <div className="grid gap-3">
      <StatusLegend values={dateStates} />
      {error ? <Card><ErrorState error={error} onRetry={onRetry} /></Card>
        : !rows.length ? <Card><EmptyState>No delivery dates in this run.</EmptyState></Card>
          : rows.map((row, index) => <Card key={`${row.item}:${index}`} className="grid gap-4">
            <div className="flex flex-wrap items-center gap-3">
              <StatusBadge value={row.state} /><span>{row.item}</span><Confidence value={row.confidence} />
            </div>
            <h2>{row.action || 'not computed'}</h2>
            <div className="grid grid-cols-2 gap-4 min-[1000px]:grid-cols-6">
              {/* submit_by = order_by_earliest (long lead). order_by_latest is the short-lead submit date the at-risk action names. */}
              <Fact label="Submit by (long lead)">{row.submit_by ?? 'not computed'}</Fact>
              <Fact label="Submit by (short lead)">{row.order_by_latest}</Fact>
              <Fact label="Approve by">{row.approve_by || 'not computed'}</Fact>
              <Fact label="Required on site">{requiredOnSite(row)}</Fact>
              <Fact label="Spare days">{spareDays(row).replace(' spare days', '')}</Fact>
              <Fact label="Review cycles">{row.cycles ?? 'not computed'}</Fact>
            </div>
            <div><h3>Drivers</h3>
              {row.drivers?.length ? <ul className="list-disc space-y-1 pl-4 [overflow-wrap:anywhere]">{row.drivers.map((driver, i) => <li key={i}>{driver}</li>)}</ul>
                : <p className="text-muted-foreground">not computed</p>}
            </div>
            {!!scheduleScreens(run, row).length && <div><h3>Interface screens holding release</h3>
              <ul className="list-disc space-y-1 pl-4">{scheduleScreens(run, row).map(screen => <li key={interfaceKey(screen)}>
                <a className="underline underline-offset-4" href={href(run.id, 'interfaces', { interface: interfaceKey(screen) })}>{label(screen.rule)} {screen.from_package} → {screen.to_package}: {interfaceValue(screen)}</a>
              </li>)}</ul>
            </div>}
            {!!scheduleFindings(run, row).length && <div><h3>Open findings</h3>
              <ul className="list-disc space-y-1 pl-4">{scheduleFindings(run, row).map(({ finding, target }, i) => <li key={i}>
                <a className="underline underline-offset-4" href={href(run.id, 'compliance', target)}>{finding.requirement_id} · {fileName(finding.doc)}</a>
              </li>)}</ul>
            </div>}
            <details className="text-xs text-muted-foreground"><summary>Calculation</summary><p className="pt-2 [overflow-wrap:anywhere]">{row.calc || 'not computed'}</p></details>
          </Card>)}
    </div>
  </>
}
