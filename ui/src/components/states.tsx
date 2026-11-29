import type { ReactNode } from 'react'
import { Check } from 'lucide-react'
import { Button } from './ui/button.tsx'
import { Skeleton } from './ui/skeleton.tsx'
import { cn } from '../lib/utils.ts'

/** Grey rows (or one block) at the size of the real content. */
export function Loading({ rows = 4, height }: { rows?: number; height?: number }) {
  return <div role="status" aria-label="Loading" className="grid">
    {height ? <Skeleton style={{ height }} /> : Array.from({ length: rows }, (_, index) =>
      <div key={index} className="flex h-11 items-center border-b border-rule last:border-0"><Skeleton className={cn('h-3.5', index % 2 ? 'w-4/5' : 'w-3/5')} /></div>)}
  </div>
}

/** One sentence and a way forward. */
export function ErrorState({ error, onRetry }: { error: string; onRetry: () => void }) {
  return <div role="status" className="animate-[fade-in_250ms_cubic-bezier(0.22,1,0.36,1)] flex min-h-24 flex-wrap items-center justify-between gap-3 text-muted-foreground">
    <p>{error}</p>
    <Button onClick={onRetry}>Retry</Button>
  </div>
}

/** Live copy feedback. The status region stays mounted so screen readers announce it; the text inside
 *  re-keys to fade in, and a successful copy gets a check. */
export function CopyStatus({ message }: { message: string }) {
  return <span role="status">{message && <span key={message} className="inline-flex animate-[fade-in_150ms_cubic-bezier(0.22,1,0.36,1)] items-center gap-1">
    {message === 'Copied' && <Check className="size-3.5 text-positive" aria-hidden="true" />}{message}
  </span>}</span>
}

/** The frame stays; one sentence says what is absent and, where possible, what to do. */
export function EmptyState({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cn('animate-[fade-in_250ms_cubic-bezier(0.22,1,0.36,1)] flex min-h-24 items-center rounded-lg border border-dashed border-input bg-raised/40 px-4 py-3 text-muted-foreground', className)}>
    <p>{children}</p>
  </div>
}
