import type { ReactNode } from 'react'
import { motion, type HTMLMotionProps } from 'motion/react'
import { cn } from '../../lib/utils.ts'
import { reveal } from '../../lib/motion.ts'

// Hairline card: 1px border, radius 12, padding 20, a near-invisible lift in light mode.
// Fades up as it enters the viewport (once), on load and while scrolling.
export function Card({ className, ...props }: HTMLMotionProps<'section'>) {
  return <motion.section {...reveal} className={cn('min-w-0 rounded-xl border bg-card p-5 text-card-foreground shadow-card', className)} {...props} />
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
