import type { ComponentProps } from 'react'
import { cn } from '../../lib/utils'

// Grey block at the real size; no shimmer.
export function Skeleton({ className, ...props }: ComponentProps<'div'>) {
  return <div className={cn('rounded-md bg-muted', className)} {...props} />
}
