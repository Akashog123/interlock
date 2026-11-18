import type { ComponentProps } from 'react'
import { cn } from '../../lib/utils'

// Ledger table: grey 12px headers with no fill, 44px rows on 1px rules, numbers right-aligned.
// `stack` turns rows into two-line cards on phones (cells need data-label).
export function Table({ className, stack = true, ...props }: ComponentProps<'table'> & { stack?: boolean }) {
  return <div className="w-full overflow-x-auto">
    <table className={cn('w-full border-collapse text-sm', stack && 'table-stack', className)} {...props} />
  </div>
}
export function TableHeader(props: ComponentProps<'thead'>) {
  return <thead {...props} />
}
export function TableBody(props: ComponentProps<'tbody'>) {
  return <tbody {...props} />
}
export function TableRow({ className, ...props }: ComponentProps<'tr'>) {
  return <tr className={cn('h-11 border-b border-rule last:border-0 data-[selected=true]:bg-active', className)} {...props} />
}
export function TableHead({ className, ...props }: ComponentProps<'th'>) {
  return <th className={cn('h-9 border-b border-rule px-3 text-left align-middle text-xs font-normal text-muted-foreground first:pl-0 last:pr-0', className)} {...props} />
}
export function TableCell({ className, ...props }: ComponentProps<'td'>) {
  return <td className={cn('px-3 py-2 align-middle first:pl-0 last:pr-0', className)} {...props} />
}
