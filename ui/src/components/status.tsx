import type { ReactNode } from 'react'
import { Badge } from './ui/badge'
import { Tooltip } from './ui/tooltip'
import type { DateRun, State, Verdict } from '../types'

type DateState = DateRun['results'][number]['state']
export type StatusValue = Verdict | State | DateState
type Tone = 'positive' | 'negative' | 'warning' | 'neutral'

// One home for what every status means. The product screens; a person decides — never "fails".
export const statuses: Record<StatusValue, { label: string; tone: Tone; meaning: string }> = {
  complies: { label: 'Complies', tone: 'positive', meaning: 'The supplier document states a value that meets the requirement, and the quote was found on its page.' },
  deviates: { label: 'Deviates', tone: 'negative', meaning: 'The supplier document states something different from the requirement. A person decides whether to accept it.' },
  missing: { label: 'Missing', tone: 'neutral', meaning: 'Not found in this supplier document. Check other volumes before asking the supplier.' },
  needs_human: { label: 'Needs a person', tone: 'warning', meaning: 'Interlock could not decide from the documents. Read the cited pages and decide.' },
  PASS: { label: 'Pass', tone: 'positive', meaning: 'The screened value is inside the limit with margin (fault duty: at or under 90% of the rating).' },
  INVESTIGATE: { label: 'Investigate', tone: 'negative', meaning: 'An assumption the design relied on no longer holds. An engineer reviews the study before release.' },
  INDETERMINATE: { label: 'Indeterminate', tone: 'warning', meaning: 'An input or link is missing, so the rule could not screen. Supply what it lists as needed.' },
  on_track: { label: 'On track', tone: 'positive', meaning: 'Every estimate in the order-by range leaves spare days.' },
  at_risk: { label: 'At risk', tone: 'warning', meaning: 'Some estimates in the order-by range leave no spare days.' },
  past_order_by: { label: 'Past order-by', tone: 'negative', meaning: 'No estimate in the order-by range leaves spare days.' },
}

/** Status pill; hovering shows what the state means. The legend carries the same text for keyboard users. */
export function StatusBadge({ value }: { value: StatusValue }) {
  const status = statuses[value]
  return <Tooltip content={status.meaning}><Badge tone={status.tone}>{status.label}</Badge></Tooltip>
}

/** Confidence metadata uses the same treatment for findings, requirements and changes. */
export function Confidence({ value }: { value?: number | null }) {
  return <span className="text-xs text-muted-foreground">Confidence {value ?? 'not recorded'}</span>
}

export const interfaceStates: State[] = ['PASS', 'INVESTIGATE', 'INDETERMINATE']
export const verdictStates: Verdict[] = ['complies', 'deviates', 'missing', 'needs_human']

/** A closed disclosure that explains every state used on the screen. */
export function StatusLegend({ values, children }: { values: StatusValue[]; children?: ReactNode }) {
  return <details className="group text-xs text-muted-foreground">
    <summary className="w-fit underline decoration-input underline-offset-4 hover:text-foreground">What the states mean</summary>
    <dl className="mt-3 grid gap-2 sm:grid-cols-[max-content_1fr] sm:gap-x-3">
      {values.map(value => <div key={value} className="contents">
        <dt><Badge tone={statuses[value].tone}>{statuses[value].label}</Badge></dt>
        <dd className="mb-1 sm:mb-0">{statuses[value].meaning}</dd>
      </div>)}
      {children}
    </dl>
  </details>
}
