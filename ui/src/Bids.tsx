import { useEffect, useRef, useState } from 'react'
import './vendor/charts.js'
import { bidMatrix, deliveryOptions, findingTarget, label, number, priceGroups, reasonParts, signed, stepError } from './derive'
import { href } from './router'
import type { Bid, DateResult, Finding, LevelResult, RunData } from './types'
import { FileRef, Quote, ShowPage } from './components/evidence'
import { TabBar } from './components/layout'
import { PageHeader } from './components/page-header'
import { EmptyState, ErrorState } from './components/states'
import { Confidence, StatusBadge, StatusLegend, statuses, verdictStates } from './components/status'
import { Badge } from './components/ui/badge'
import { Button } from './components/ui/button'
import { Card, CardHeader } from './components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from './components/ui/table'

function Prices({ bids, unit, recommended }: { bids: Bid[]; unit: string; recommended?: string | null }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!ref.current) return
    window.Charts.barList(ref.current, bids.map(bid => ({ label: `Bidder ${bid.bidder}`, value: bid.price!.value })), {
      thin: false, format: value => `${unit} ${number(value)}`,
    })
    // Full-row bars from zero; the recommended bidder is the one accent, the rest stay muted.
    ref.current.querySelectorAll('li').forEach((row, index) => {
      const bar = row.firstElementChild?.firstElementChild as HTMLElement | null
      if (bar) bar.style.background = bids[index].bidder === recommended
        ? 'color-mix(in srgb, var(--chart-1) 30%, transparent)' : 'color-mix(in srgb, var(--chart-2) 18%, transparent)'
    })
  }, [bids, unit, recommended])
  const description = bids.map(bid => `Bidder ${bid.bidder}: ${unit} ${number(bid.price!.value)}`).join('; ')
  return <div className="grid gap-3">
    <h3>{unit}</h3>
    <div ref={ref} role="img" aria-label={`Price comparison: ${description}`} />
    <ul aria-label={`Sources for ${unit}`} className="grid gap-2">{bids.map(bid => <li key={bid.bidder}
      className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
      <span>Bidder {bid.bidder}{bid.bidder === recommended && ' · Recommended'} ·{' '}
        <FileRef doc={bid.doc} page={bid.price!.cite.page} />
      </span>
      <ShowPage cite={bid.price!.cite} />
    </li>)}</ul>
  </div>
}

/** Display-only tidy of recorded award reasons: money as printed on bids, one verdict per excluded item. */
function awardText(text: string): string {
  return text
    .replace(/\b(\d{4,}(?:\.\d+)?) ([A-Z]{3})\b/g, (_, value: string, unit: string) => `${unit} ${number(Number(value))}`)
    .replace(/(R\d+): (\w+): model reading: \2;\s*/g, '$1 $2 · ')
    .replace(/(R\d+): (complies|deviates|missing|needs_human): /g, '$1 $2 · ')
}

function AwardCard({ run, level, retry }: { run: RunData; level?: LevelResult; retry: () => void }) {
  const award = level?.award
  const options = deliveryOptions(run)
  const error = stepError(level)
  return <Card className="grid content-start gap-3">
    <CardHeader title="Award recommendation" className="mb-0" />
    {error ? <ErrorState error={error} retry={retry} /> : <>
      {award ? <>
        {award.state === 'recommend' && award.bidder && <p className="w-fit rounded-md bg-pill-positive px-3 py-2 font-semibold text-pill-positive-ink">
          Recommended: Bidder {award.bidder}
        </p>}
        {!!options.length && <div className="grid gap-3 sm:grid-cols-2" aria-label="Price and delivery options">
          {options.map(({ bid, delivery }) => <div key={bid.bidder} className="grid content-start gap-2 rounded-md bg-muted p-3">
            <h3>Bidder {bid.bidder}</h3>
            <p>{bid.price!.unit} {number(bid.price!.value)}</p>
            <FileRef doc={bid.price!.cite.doc} page={bid.price!.cite.page} /><ShowPage cite={bid.price!.cite} />
            <DeliveryState delivery={delivery} />
          </div>)}
        </div>}
        <ul className="list-disc space-y-3 pl-4">{award.reasons.map((text, index) => <li key={index}>
          <div className="grid gap-2">{reasonParts(run, text).map((part, partIndex) => part.cite
            ? <Quote key={partIndex} cite={part.cite} /> : <p key={partIndex}>{awardText(part.text)}</p>)}</div>
        </li>)}</ul>
        {award.state === 'needs_human' && <div className="grid gap-2">
          <h3>Open items</h3>
          {award.open_items.length ? <ul className="list-disc space-y-1 pl-4">
            {award.open_items.map((text, index) => <li key={index}>{text}</li>)}
          </ul> : <p className="text-xs text-muted-foreground">Review the reasons above before making an award.</p>}
        </div>}
        <Confidence value={award.confidence} />
      </> : <EmptyState>No award decision recorded.</EmptyState>}
    </>}
  </Card>
}

function PriceCard({ run, level, retry }: { run: RunData; level?: LevelResult; retry: () => void }) {
  const prices = priceGroups(run)
  const error = stepError(run.steps.bids)
  return <Card className="grid content-start gap-3">
    <CardHeader title="Price comparison" className="mb-0" />
    {error ? <ErrorState error={error} retry={retry} /> : <>
      {prices.groups.length > 1 && <p className="text-xs text-muted-foreground">
        Different printed currencies or units are shown on separate scales.
      </p>}
      {prices.groups.map(group => <Prices key={group.unit} {...group}
        recommended={level?.award?.state === 'recommend' ? level.award.bidder : null} />)}
      {prices.unpriced.map(bid => <div className="grid gap-2" key={bid.bidder}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span>Bidder {bid.bidder}</span><StatusBadge value="needs_human" />
        </div>
        <p className="text-xs text-muted-foreground">{bid.price
          ? 'Price quote is unverified, or its amount or unit is unavailable.' : 'No price was supplied.'}</p>
        <FileRef doc={bid.doc} />
      </div>)}
      {!prices.groups.length && !prices.unpriced.length && <EmptyState>No bids recorded.</EmptyState>}
    </>}
  </Card>
}

function MatrixCell({ run, finding, bidder, id }: { run: RunData; finding?: Finding; bidder: string; id: string }) {
  if (!finding) return <span className="text-muted-foreground">—</span>
  return <a className="inline-flex underline-offset-4 hover:underline"
    href={href(run.id, 'compliance', findingTarget(run, finding))}
    aria-label={`${id}, bidder ${bidder}: ${statuses[finding.verdict].label}`}>
    {finding.verdict === 'complies' ? <span className="text-muted-foreground">complies</span>
      : <StatusBadge value={finding.verdict} />}
  </a>
}

function DeliveryState({ delivery }: { delivery: DateResult }) {
  return <div className="grid justify-items-start gap-2"><StatusBadge value={delivery.state} />
    <p>{signed(delivery.spare_days_min)} to {signed(delivery.spare_days_max)} spare days</p>
  </div>
}

function DeliveryCell({ run, bidder }: { run: RunData; bidder: string }) {
  const bid = (Array.isArray(run.steps.bids) ? run.steps.bids : []).find(row => row.bidder === bidder)
  const delivery = (run.steps.level as LevelResult | undefined)?.delivery?.find(row => row.item === bidder)
  const lead = bid?.lead_time
  return <div className="grid justify-items-start gap-2">
    {lead && (!lead.cite || lead.cite.verified) ? <>
      <p>{number(lead.weeks_min)} to {number(lead.weeks_max)} weeks · {lead.basis} basis</p>
      {lead.cite && <><FileRef doc={lead.cite.doc} page={lead.cite.page} /><ShowPage cite={lead.cite} /></>}
    </> : <p className="text-muted-foreground">{lead?.cite ? 'Lead time quote is unverified.' : 'lead time not stated'}</p>}
    {delivery ? <DeliveryState delivery={delivery} /> : lead && <p className="text-muted-foreground">Delivery not computed.</p>}
  </div>
}

function Matrix({ run, retry }: { run: RunData; retry: () => void }) {
  const [onlyDifferences, setOnlyDifferences] = useState(true)
  const matrix = bidMatrix(run)
  const rows = matrix.rows.filter(row => !onlyDifferences || row.difference)
  const hidden = matrix.rows.length - rows.length
  const error = stepError(run.steps.level)
  return <Card className="grid gap-3">
    <CardHeader title="Leveling matrix" className="mb-0" meta={<Button asChild variant="secondary">
      <a href={`/api/runs/${encodeURIComponent(run.id)}/report.xlsx`}>Export to Excel</a>
    </Button>} />
    <div className="flex flex-wrap items-center justify-between gap-3">
      <TabBar label="Leveling rows" items={[
        { label: 'All rows', active: !onlyDifferences, onClick: () => setOnlyDifferences(false) },
        { label: 'Only differences', active: onlyDifferences, onClick: () => setOnlyDifferences(true) },
      ]} />
      <p className="text-xs text-muted-foreground">{hidden} rows hidden</p>
    </div>
    {error ? <ErrorState error={error} retry={retry} /> : <>
      {!rows.length && <EmptyState>{matrix.rows.length
        ? 'No differences between the recorded bids.' : 'No requirements were leveled.'}</EmptyState>}
      {!!matrix.bidders.length && <Table aria-label="Leveling matrix">
        <TableHeader><TableRow><TableHead>Requirement</TableHead>
          {matrix.bidders.map(bidder => <TableHead key={bidder}>Bidder {bidder}</TableHead>)}
          <TableHead>Shared gap</TableHead>
        </TableRow></TableHeader>
        <TableBody><TableRow>
          <TableCell>Delivery</TableCell>
          {matrix.bidders.map(bidder => <TableCell key={bidder} className="max-[640px]:basis-full" data-label={`Bidder ${bidder}`}>
            <DeliveryCell run={run} bidder={bidder} />
          </TableCell>)}
          <TableCell className="max-[640px]:hidden"><span className="sr-only">Delivery is shown per bidder</span></TableCell>
        </TableRow>{rows.map(row => <TableRow key={row.requirement_id}>
          <TableCell><details>
            <summary className="[overflow-wrap:anywhere]">
              <span className="font-mono text-xs text-muted-foreground">{row.requirement_id}</span>{' '}
              {row.requirement ? label(row.requirement.parameter) : 'Requirement unavailable'}
            </summary>
            <p className="pt-2 text-xs text-muted-foreground">{row.requirement?.verified
              ? `“${row.requirement.quote}”` : 'Needs a person: no verified requirement quote recorded.'}</p>
            {row.requirement && <Confidence value={row.requirement.confidence} />}
          </details></TableCell>
          {matrix.bidders.map(bidder => <TableCell key={bidder} data-label={`Bidder ${bidder}`}>
            <MatrixCell run={run} finding={row.cells.find(cell => cell.bidder === bidder)?.finding}
              bidder={bidder} id={row.requirement_id} />
          </TableCell>)}
          {row.shared_gap ? <TableCell data-label="Shared gap"><Badge tone="warning">No bidder meets this</Badge></TableCell>
            : <TableCell className="max-[640px]:hidden"><span className="sr-only">No shared gap</span></TableCell>}
        </TableRow>)}</TableBody>
      </Table>}
      <StatusLegend values={[...verdictStates, 'on_track', 'at_risk', 'past_order_by']} />
    </>}
  </Card>
}

export default function Bids({ run, retry }: { run: RunData; retry: () => void }) {
  const level = run.steps.level as LevelResult | undefined
  const award = level?.award
  let finding = 'No award decision recorded.'
  if (award) {
    const recommendation = award.state === 'recommend' && award.bidder ? `Recommend bidder ${award.bidder}` : 'Needs a person'
    finding = `${recommendation} · ${bidMatrix(run).bidders.length} bids · confidence ${number(award.confidence)}`
  }
  return <>
    <PageHeader title="Bids" finding={finding} run={run} />
    <div className="grid gap-3">
      <div className="grid gap-3 min-[1000px]:grid-cols-2">
        <AwardCard run={run} level={level} retry={retry} />
        <PriceCard run={run} level={level} retry={retry} />
      </div>
      <Matrix run={run} retry={retry} />
    </div>
  </>
}
