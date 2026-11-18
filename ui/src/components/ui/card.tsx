import type { ComponentProps, ReactNode } from 'react'
import { cn } from '../../lib/utils'

// Flat card: 1px border, radius 8, padding 20, no shadow at rest.
export function Card({ className, ...props }: ComponentProps<'section'>) {
  return <section className={cn('min-w-0 rounded-lg border bg-card p-5 text-card-foreground', className)} {...props} />
}

/** Title on the left, a count or one action on the right, both on one baseline. */
export function CardHeader({ title, meta, className, children }: {
  title: ReactNode
  meta?: ReactNode
  className?: string
  children?: ReactNode
}) {
  return <header className={cn('mb-3 flex min-h-8 flex-wrap items-center justify-between gap-x-3 gap-y-1', className)}>
    <h2>{title}</h2>
    {meta && <div className="flex min-w-0 max-w-full flex-wrap items-center gap-3 text-xs text-muted-foreground">{meta}</div>}
    {children}
  </header>
}
