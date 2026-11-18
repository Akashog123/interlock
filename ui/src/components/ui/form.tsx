import type { ComponentProps } from 'react'
import { cn } from '../../lib/utils'

const control = 'w-full rounded-md border border-input bg-card px-3 text-sm placeholder:text-faint disabled:opacity-60'

export function Input({ className, ...props }: ComponentProps<'input'>) {
  return <input className={cn(control, 'h-9', className)} {...props} />
}
export function Textarea({ className, ...props }: ComponentProps<'textarea'>) {
  return <textarea className={cn(control, 'min-h-28 resize-y py-2', className)} {...props} />
}
/** Native select (shadcn "native-select"): keyboard and mobile pickers for free. */
export function NativeSelect({ className, ...props }: ComponentProps<'select'>) {
  return <select className={cn(control, 'h-9 truncate pr-8', className)} {...props} />
}
export function Label({ className, ...props }: ComponentProps<'label'>) {
  return <label className={cn('text-sm font-medium', className)} {...props} />
}
