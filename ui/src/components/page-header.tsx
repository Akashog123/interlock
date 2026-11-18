import type { ReactNode } from 'react'
import type { RunData } from '../types'
import { replayed, runCost } from '../derive'

/** One h1 per screen, with a finding, replay accounting and at most one action. */
export function PageHeader({ title, finding, note, action, run }: {
  title: string
  finding?: ReactNode
  note?: ReactNode
  action?: ReactNode
  run?: RunData
}) {
  const replay = run && replayed(run.summary, run.steps) && runCost(run.summary, run.steps)
  const detail = note ?? replay
  return <header className="mb-3 flex flex-wrap items-start justify-between gap-3">
    <div className="grid min-w-0 flex-1 basis-64 gap-1">
      <h1>{title}</h1>
      {finding && <p className="text-muted-foreground">{finding}</p>}
      {detail && <p className="text-xs text-muted-foreground">{detail}</p>}
    </div>
    {action}
  </header>
}
