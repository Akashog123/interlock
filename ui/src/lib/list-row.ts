import { cn } from './utils.ts'

/** A selectable two-line row for list panes (requirements, review queue). */
export const listRow = (selected: boolean) => cn(
  'grid w-full min-h-16 grid-cols-[minmax(0,1fr)] content-center gap-1 border-b border-rule px-4 py-3 text-left transition-colors last:border-0 hover:bg-accent focus-visible:-outline-offset-2',
  selected && 'bg-active hover:bg-active',
)
