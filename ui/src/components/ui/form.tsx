import type { ComponentProps } from 'react'
import { ChevronDown } from 'lucide-react'
import { cn } from '../../lib/utils.ts'

const control = 'w-full rounded-md border border-input bg-card px-3 text-sm shadow-card transition-colors placeholder:text-faint hover:border-faint/60 focus-visible:border-ring disabled:opacity-60'

export function Input({ className, ...props }: ComponentProps<'input'>) {
  return <input className={cn(control, 'h-9', className)} {...props} />
}
export function Textarea({ className, ...props }: ComponentProps<'textarea'>) {
  return <textarea className={cn(control, 'min-h-28 resize-y py-2', className)} {...props} />
}
/**
 * Native select (shadcn "native-select"): keyboard and mobile pickers for free. The browser arrow is hidden and
 * drawn here, because each engine places its own arrow differently and some push it outside narrow boxes.
 */
export function NativeSelect({ className, ...props }: ComponentProps<'select'>) {
  return <span className="relative block min-w-0">
    <select className={cn(control, 'h-9 appearance-none truncate pr-8', className)} {...props} />
    <ChevronDown aria-hidden="true" className="pointer-events-none absolute top-1/2 right-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
  </span>
}
export function Label({ className, ...props }: ComponentProps<'label'>) {
  return <label className={cn('text-sm font-medium', className)} {...props} />
}
