// Owns schedule presentation.
import { spareDays } from '../domain/derive.ts'
import { dateStates } from '../lib/status.ts'
import { escapedActivity, fileName, interfaceKey, label, interfaceValue, number, recoveryEvidence, requiredOnSite, scheduleActivities, scheduleFindings, scheduleScreens, scheduleRows, stepError } from '../domain/derive.ts'
import { href } from '../state/router.ts'
import type { EquivalentsResult, EquivalentState, InterfaceResult, RecoveryPlan, RunData } from '../domain/types.ts'
import { Fact } from '../components/layout.tsx'
import { PageHeader } from '../components/page-header.tsx'
import { EmptyState, ErrorState } from '../components/states.tsx'
import { Confidence, StatusBadge, StatusLegend } from '../components/status.tsx'
import { Badge } from '../components/ui/badge.tsx'
import { Card } from '../components/ui/card.tsx'

const stopped = (line: string) => line.includes('not eligible') || line.includes('pass alone but not together')
/** Kind tokens only. An item name may itself contain an underscore. */
const offerName = (pick: string) => pick.replace(': air_freight offer ', ': air freight offer ')
const textList = (value: unknown) => (Array.isArray(value) ? value : []).filter((x): x is string => typeof x === 'string')
/** `<item>: <kind> offer <n>`. The kind token is anchored at the end, the same way offerName rewrites air_freight. */
const pickParts = (pick: string) => {
  const match = /^(.+): (expedite|substitute|resequence|air_freight) offer \d+$/.exec(pick)
  return match ? { item: match[1], kind: match[2].replace('_', ' ') } : null
}
/** Recovery line for this item's pick. A line that is not that confirm statement stays the pick label. */
function pickBeside(plan: RecoveryPlan, item: string): { kind: string; text: string } | null {
  const picks = textList(plan.picks)
  const lines = textList(plan.lines)
  for (let index = 0; index < picks.length; index++) {
    const pick = picks[index]
    const parts = pickParts(pick)
    if (!parts || parts.item !== item) continue
    const line = lines[index]
    const text = line && !stopped(line) && line.includes(parts.kind) ? line : offerName(pick)
    return { kind: parts.kind, text }
  }
  return null
}

// A damages comparison saved before 16 Dec has no confirmation clause; code never reads the rest of the contract.
const DAMAGES_CHECK = 'a person confirms the clause has no cap, condition or tier'
const withDamagesCheck = (line: string) =>
  line.includes('vs liquidated damages') && !line.includes(DAMAGES_CHECK) ? `${line} (${DAMAGES_CHECK})` : line

function RecoveryCard({ plan, run }: { plan: RecoveryPlan; run: RunData }) {
  const picks = textList(plan.picks)
  const openItems = textList(plan.open_items)
  const lines = textList(plan.lines).map(withDamagesCheck)
  const held = plan.state !== 'firm' || openItems.length > 0
  const failed = lines.filter(stopped)
  const noted = lines.filter(line => !stopped(line))
  const quiet = noted[0]?.startsWith('no item needs recovery') ? 'Every item is on time' : noted[0]
  const recorded = picks.length || held ? noted : noted.slice(1)
  const premium = plan.total_premium
  const currency = typeof plan.currency === 'string' ? plan.currency : ''
  const evidence = recoveryEvidence(run)
  const openList = !!openItems.length && <div className="grid gap-2">
    <h3>Held for a person</h3>
    <ul className="list-disc space-y-1 pl-4 [overflow-wrap:anywhere]">{openItems.map((line, index) => <li key={index}>{line}</li>)}</ul>
  </div>
  const failedList = !!failed.length && <div className="grid gap-2">
    <h3>Why an offer was not used</h3>
    <ul className="list-disc space-y-1 pl-4 [overflow-wrap:anywhere]">{failed.map((line, index) => <li key={index}>{line}</li>)}</ul>
  </div>
  const chosen = !!picks.length && <div className="grid gap-2">
    <h3>{held ? 'Offer the plan would use once cleared' : 'Chosen offers'}</h3>
    <ul className="list-disc space-y-1 pl-4 [overflow-wrap:anywhere]">{picks.map((pick, index) => <li key={`${pick}:${index}`}>{offerName(pick)}</li>)}</ul>
  </div>
  return <Card className="grid gap-4">
    <div className="grid gap-2">
      <div className="flex flex-wrap items-center gap-3">
        {held && <StatusBadge value="needs_human" />}
        <h2>Recovery plan</h2>
      </div>
      {held ? <p>Clear these lines before an offer is used.</p> : !!picks.length && <p>{premium ? 'Not confirmed yet: ask whether each quoted price is the whole price before paying.' : 'Firm: the chosen offers are quoted at no cost.'}</p>}
      {!held && !picks.length && <p>{quiet ?? 'No offer was chosen'}</p>}
    </div>
    {openList}
    {failedList}
    {chosen}
    {!!recorded.length && <div className="grid gap-2">
      <h3>Recorded</h3>
      <ul className="list-disc space-y-1 pl-4 [overflow-wrap:anywhere]">{recorded.map((line, index) => <li key={index}>{line}</li>)}</ul>
    </div>}
    {premium != null && Number.isFinite(premium) && <Fact label={held ? 'Premium (not confirmed)' : 'Premium'}>
      <span className="tabular-nums">{currency ? `${currency} ` : ''}{number(premium)}</span>
    </Fact>}
    {typeof plan.confidence === 'number' && <Confidence value={plan.confidence} />}
    {!!evidence.length && <div className="grid gap-2">
      <h3>Supporting evidence</h3>
      <ul className="list-disc space-y-1 pl-4 [overflow-wrap:anywhere]">{evidence.map((line, index) => <li key={`${line}:${index}`}>{line}</li>)}</ul>
    </div>}
  </Card>
}

const equivalentTone: Record<EquivalentState, 'positive' | 'negative' | 'warning'> = {
  supported: 'positive', needs_human: 'warning', falls_short: 'negative',
}
const verdictText = { equivalent_found: 'Equivalent found', no_verified_equivalent: 'No verified equivalent' }
const screenLine = (screen: InterfaceResult) => `${screen.rule} ${screen.state} ${interfaceValue(screen)}`
function equivalentsOf(run: RunData): EquivalentsResult | null {
  const step = run.steps.equivalents
  if (!step || Array.isArray(step) || !('candidates' in step) || !Array.isArray(step.candidates)) return null
  if (step.verdict !== 'equivalent_found' && step.verdict !== 'no_verified_equivalent') return null
  if (step.error) return null
  return step
}

function EquivalentsCard({ step }: { step: EquivalentsResult }) {
  return <Card className="grid gap-4">
    <div className="grid gap-2">
      <h2>Equivalents in the library</h2>
      <Fact label="Verdict">{verdictText[step.verdict]}</Fact>
    </div>
    {step.candidates.map((candidate, index) => <div key={`${candidate.id}:${index}`} className="grid gap-3 border-t border-rule pt-4">
      <div className="flex flex-wrap items-center gap-3">
        <Badge tone={equivalentTone[candidate.state]}>{candidate.state}</Badge>
        <span className="font-mono text-xs">{candidate.id}</span>
        {candidate.model && <span>{candidate.model}</span>}
        {candidate.sample && <Badge tone="neutral">Sample sheet</Badge>}
      </div>
      {candidate.state === 'falls_short' && !!candidate.gate && <Fact label="Gate">{candidate.gate}</Fact>}
      {(candidate.state === 'needs_human' || candidate.state === 'falls_short') && !!candidate.blockers.length && <div className="grid gap-2">
        <h3>Blockers</h3>
        <ul className="list-disc space-y-1 pl-4 [overflow-wrap:anywhere]">{candidate.blockers.map((blocker, blockerIndex) => <li key={blockerIndex}>{blocker}</li>)}</ul>
      </div>}
      {!!candidate.screens.length && <div className="grid gap-2">
        <h3>Screens</h3>
        <ul className="list-disc space-y-1 pl-4 [overflow-wrap:anywhere]">{candidate.screens.map((screen, screenIndex) =>
          <li key={`${screen.rule}:${screen.from_package}->${screen.to_package}:${screenIndex}`}>{screenLine(screen)}</li>)}</ul>
      </div>}
      {!!candidate.warnings.length && <div className="grid gap-2">
        <h3>Warnings</h3>
        <ul className="list-disc space-y-1 pl-4 [overflow-wrap:anywhere]">{candidate.warnings.map((warning, warningIndex) => <li key={warningIndex}>{warning}</li>)}</ul>
      </div>}
      <Fact label="Unchecked rows"><span className="tabular-nums">{candidate.unchecked_rows}</span></Fact>
    </div>)}
    <p className="text-muted-foreground">A supported sheet is a candidate for an engineer, not an approval.</p>
  </Card>
}

export default function Schedule({ run, onRetry }: { run: RunData; onRetry: () => void }) {
  const rows = scheduleRows(run)
  const error = stepError(run.steps.dates)
  const recovery = !error && run.steps.dates && !Array.isArray(run.steps.dates) && 'recovery' in run.steps.dates ? run.steps.dates.recovery : undefined
  const equivalents = equivalentsOf(run)
  return <>
    <PageHeader title="Schedule" finding="Which item holds the project up, and what do we do now?" run={run} />
    <div className="grid gap-3">
      <StatusLegend values={dateStates} />
      {recovery && <RecoveryCard plan={recovery} run={run} />}
      {equivalents && <EquivalentsCard step={equivalents} />}
      {error ? <Card><ErrorState error={error} onRetry={onRetry} /></Card>
        : !rows.length ? <Card><EmptyState>No delivery dates in this run.</EmptyState></Card>
          : rows.map((row, index) => {
            const activities = scheduleActivities(run, row.item)
            const choice = recovery ? pickBeside(recovery, row.item) : null
            return <Card key={`${row.item}:${index}`} className="grid gap-4">
            <div className="flex flex-wrap items-center gap-3">
              <StatusBadge value={row.state} /><span>{row.item}</span><Confidence value={row.confidence} />
            </div>
            <div className="grid gap-2">
              <h2>{row.action || 'not computed'}</h2>
              {choice && <Fact label={`with the ${choice.kind}`}>{choice.text}</Fact>}
            </div>
            <div className="grid grid-cols-2 gap-4 min-[1000px]:grid-cols-6">
              {/* submit_by = order_by_earliest (long lead). order_by_latest is the short-lead submit date the at-risk action names. */}
              <Fact label="Submit by (long lead)">{row.submit_by ?? 'not computed'}</Fact>
              <Fact label="Submit by (short lead)">{row.order_by_latest}</Fact>
              <Fact label="Approve by">{row.approve_by || 'not computed'}</Fact>
              <Fact label="Required on site">{requiredOnSite(row)}</Fact>
              <Fact label="Spare days">{spareDays(row).replace(' spare days', '')}</Fact>
              <Fact label="Review cycles">{row.cycles ?? 'not computed'}</Fact>
            </div>
            {!!activities.length && <div><h3>Activity</h3>
              <ul className="list-disc space-y-1 pl-4 [overflow-wrap:anywhere]">{activities.map((activity, activityIndex) => {
                const dated = /^\d{4}-\d{2}-\d{2}$/.test(activity.need_by)
                return <li key={`${activity.row}:${activityIndex}`}>
                  {Number.isInteger(activity.row) && <>row {activity.row}{' · '}</>}
                  {dated ? <time dateTime={activity.need_by}>{activity.need_by}</time> : escapedActivity(activity.need_by)}
                  {' '}{escapedActivity(activity.activity)}
                </li>
              })}</ul>
            </div>}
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
          </Card> })}
    </div>
  </>
}
