import type { ComponentProps } from 'react'
import { cva, type VariantProps } from 'class-variance-authority'
import { cn } from '../../lib/utils.ts'

const dot = 'before:size-1.5 before:shrink-0 before:rounded-full before:bg-current before:opacity-80'

const badgeVariants = cva(
  'inline-flex h-5 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-2 text-xs font-medium',
  {
    variants: {
      tone: {
        positive: `bg-pill-positive text-pill-positive-ink ${dot}`,
        negative: `bg-pill-negative text-pill-negative-ink ${dot}`,
        warning: `bg-pill-warning text-pill-warning-ink ${dot}`,
        neutral: 'bg-pill-neutral text-pill-neutral-ink',
      },
    },
    defaultVariants: { tone: 'neutral' },
  },
)

export function Badge({ className, tone, ...props }: ComponentProps<'span'> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ tone }), className)} {...props} />
}
