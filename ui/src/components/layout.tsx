import type { ComponentProps, ReactNode } from 'react'
import { ChevronLeft } from 'lucide-react'
import { cn } from '../lib/utils'

/** A selectable two-line row for list panes (requirements, review queue). */
export const listRow = (selected: boolean) => cn(
  'grid w-full min-h-16 grid-cols-[minmax(0,1fr)] content-center gap-1 border-b border-rule px-4 py-3 text-left transition-colors last:border-0 hover:bg-accent focus-visible:-outline-offset-2',
  selected && 'bg-active hover:bg-active',
)

/**
 * List pane + detail pane. Below 780px only one pane shows: the list until something is
 * selected, then the detail with a back link.
 */
export function ListDetail({ selected, list, detail, backHref, backLabel, className, detailClassName }: {
  selected: boolean
  list: ReactNode
  detail: ReactNode
  backHref: string
  backLabel: string
  className?: string
  detailClassName?: string
}) {
  return <div className={cn('grid items-start gap-3 min-[781px]:grid-cols-[minmax(280px,360px)_minmax(0,1fr)]', className)}>
    <div className={cn('min-w-0', selected && 'max-[780px]:hidden')}>{list}</div>
    <div className={cn('grid min-w-0 gap-3', !selected && 'max-[780px]:hidden', detailClassName)}>
      <a
        data-back href={backHref}
        className="flex w-fit items-center gap-1 text-sm underline-offset-4 hover:underline min-[781px]:hidden"
      ><ChevronLeft className="size-4" />{backLabel}</a>
      {detail}
    </div>
  </div>
}

/** Underline tabs on a 1px rule. Items are links (routes) or buttons (local state). */
export function TabBar({ label, items }: {
  label: string
  items: { label: ReactNode; active: boolean; href?: string; onClick?: () => void }[]
}) {
  const tab = (active: boolean) => cn(
    'inline-flex h-9 shrink-0 items-center whitespace-nowrap border-b-2 text-sm transition-colors focus-visible:-outline-offset-2',
    active ? 'border-foreground text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground',
  )
  // Route tabs are navigation; local filters are a group of toggle buttons.
  const Wrapper = items.some(item => item.href) ? 'nav' : 'div'
  return <Wrapper aria-label={label} role={Wrapper === 'div' ? 'group' : undefined}
    className="flex gap-5 overflow-x-auto overflow-y-hidden shadow-[inset_0_-1px_0_var(--color-border)]">
    {items.map((item, index) => item.href
      ? <a key={index} className={tab(item.active)} href={item.href} aria-current={item.active ? 'page' : undefined}>{item.label}</a>
      : <button
        key={index} type="button" className={tab(item.active)} aria-pressed={item.active} onClick={item.onClick}
      >{item.label}</button>)}
  </Wrapper>
}

/** Count card that filters a list; pressed = ink border on the active fill. */
export function StatFilter({ label, value, pressed, ...props }: ComponentProps<'button'> & {
  label: string
  value: number
  pressed: boolean
}) {
  return <button type="button" aria-pressed={pressed} className={cn(
    'grid h-[61px] content-center rounded-lg border bg-card px-3 text-left transition-colors hover:bg-accent',
    pressed && 'border-foreground bg-active ring-[0.5px] ring-foreground hover:bg-active',
  )} {...props}>
    <span className="text-[13px] text-muted-foreground">{label}</span>
    <strong className="text-base font-semibold">{value}</strong>
  </button>
}

/** Small grey label over a value, for one-row summary strips. */
export function Fact({ label, children }: { label: string; children: ReactNode }) {
  return <div className="grid min-w-0 content-start gap-1">
    <p className="text-xs text-muted-foreground">{label}</p>
    <div>{children}</div>
  </div>
}
