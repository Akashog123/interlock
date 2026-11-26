import type { DateRun, State, Verdict } from '../types'

type DateState = DateRun['results'][number]['state']
export type StatusValue = Verdict | State | DateState
export type Tone = 'positive' | 'negative' | 'warning' | 'neutral'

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

export const interfaceStates: State[] = ['PASS', 'INVESTIGATE', 'INDETERMINATE']
export const verdictStates: Verdict[] = ['complies', 'deviates', 'missing', 'needs_human']
