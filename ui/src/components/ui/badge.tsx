import type { ComponentProps } from 'react'
import { cva, type VariantProps } from 'class-variance-authority'
import { cn } from '../../lib/utils'

export const badgeVariants = cva(
  'inline-flex h-5 shrink-0 items-center whitespace-nowrap rounded-sm px-1.5 text-xs font-medium',
  {
    variants: {
      tone: {
        positive: 'bg-pill-positive text-pill-positive-ink',
        negative: 'bg-pill-negative text-pill-negative-ink',
        warning: 'bg-pill-warning text-pill-warning-ink',
        neutral: 'bg-pill-neutral text-pill-neutral-ink',
      },
    },
    defaultVariants: { tone: 'neutral' },
  },
)

export function Badge({ className, tone, ...props }: ComponentProps<'span'> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ tone }), className)} {...props} />
}
