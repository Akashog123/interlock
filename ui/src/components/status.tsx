import type { ReactNode } from 'react'
import { Badge } from './ui/badge.tsx'
import { Tooltip } from './ui/tooltip.tsx'
import { statuses } from '../lib/status.ts'
import type { StatusValue } from '../lib/status.ts'

/** Status pill; hovering shows what the state means. The legend carries the same text for keyboard users. */
export function StatusBadge({ value }: { value: StatusValue }) {
  const status = statuses[value]
  return <Tooltip content={status.meaning}><Badge tone={status.tone}>{status.label}</Badge></Tooltip>
}

/** Confidence metadata uses the same treatment for findings, requirements and changes. */
export function Confidence({ value }: { value?: number | null }) {
  return <span className="whitespace-nowrap text-xs text-muted-foreground tabular-nums">Confidence {value ?? 'not recorded'}</span>
}

/** A closed disclosure that explains every state used on the screen. */
export function StatusLegend({ values, children }: { values: readonly StatusValue[]; children?: ReactNode }) {
  return <details className="group text-xs text-muted-foreground">
    <summary className="hover:text-foreground">What the states mean</summary>
    <dl className="mt-3 grid gap-2 sm:grid-cols-[max-content_1fr] sm:gap-x-3">
      {values.map(value => <div key={value} className="contents">
        <dt><Badge tone={statuses[value].tone}>{statuses[value].label}</Badge></dt>
        <dd className="mb-1 sm:mb-0">{statuses[value].meaning}</dd>
      </div>)}
      {children}
    </dl>
  </details>
}
