import type { ReactNode } from 'react'
import { History } from 'lucide-react'
import type { RunData } from '../domain/types.ts'
import { replayed, runCost } from '../domain/derive.ts'

/** One h1 per screen, with a finding, replay accounting and at most one action. */
export function PageHeader({ title, finding, note, action, run }: {
  title: string
  finding?: ReactNode
  note?: ReactNode
  action?: ReactNode
  run?: RunData
}) {
  const replay = !note && run && replayed(run.summary, run.steps) && runCost(run.summary, run.steps)
  return <header className="mb-6 flex flex-wrap items-start justify-between gap-3">
    <div className="grid min-w-0 flex-1 basis-64 gap-1.5">
      <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1.5">
        <h1>{title}</h1>
        {replay && <span className="inline-flex h-6 items-center gap-1.5 rounded-full border border-border bg-card px-2.5 text-xs text-muted-foreground">
          <History className="size-3.5 shrink-0" aria-hidden="true" />{replay}
        </span>}
      </div>
      {finding && <p className="text-muted-foreground">{finding}</p>}
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
    </div>
    {action}
  </header>
}
