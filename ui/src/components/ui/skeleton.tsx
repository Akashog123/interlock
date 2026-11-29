import type { ComponentProps } from 'react'
import { cn } from '../../lib/utils.ts'

// Grey block at the real size; a slow 1s pulse (no sweeping shimmer).
export function Skeleton({ className, ...props }: ComponentProps<'div'>) {
  return <div className={cn('animate-[skeleton-pulse_1s_ease-in-out_infinite] rounded-md bg-muted', className)} {...props} />
}
