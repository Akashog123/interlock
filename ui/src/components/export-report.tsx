import { openItems } from '../domain/derive.ts'
import type { RunData } from '../domain/types.ts'
import { Button } from './ui/button.tsx'

/** The Excel download, with how many items it will list as still needing a person. The server builds it
 *  at download time from the same definition (interlock.review), so the count and the sheet agree. */
export function ExportReport({ run, showCount = true }: { run: RunData; showCount?: boolean }) {
  const open = openItems(run).length
  return <span className="flex flex-wrap items-center gap-3">
    {showCount && <span className="text-xs text-muted-foreground" data-open-decisions={open}>
      {open === 0 ? 'No open decisions' : `${open} open decision${open === 1 ? '' : 's'}`}
    </span>}
    <Button asChild variant="secondary">
      <a href={`/api/runs/${encodeURIComponent(run.id)}/report.xlsx`}>Export to Excel</a>
    </Button>
  </span>
}
