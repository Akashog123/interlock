import type { ComponentProps } from 'react'
import { motion, type HTMLMotionProps } from 'motion/react'
import { cn } from '../../lib/utils.ts'
import { ease, fast, reveal } from '../../lib/motion.ts'

// Ledger table: grey 12px headers with no fill, 44px rows on hairline rules, a quiet hover, numbers right-aligned.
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
// Rows fade in as they scroll into view; a lighter 4px rise than cards so nested reveals stay calm.
export function TableRow({ className, ...props }: HTMLMotionProps<'tr'>) {
  return <motion.tr {...reveal} initial={{ opacity: 0, y: 4 }} transition={{ duration: fast, ease }} className={cn('h-11 border-b border-rule transition-colors last:border-0 hover:bg-raised/50 data-[selected=true]:bg-active', className)} {...props} />
}
export function TableHead({ className, ...props }: ComponentProps<'th'>) {
  return <th className={cn('h-9 border-b border-border px-3 text-left align-middle text-xs font-medium text-muted-foreground first:pl-0 last:pr-0', className)} {...props} />
}
export function TableCell({ className, ...props }: ComponentProps<'td'>) {
  return <td className={cn('px-3 py-2 align-middle first:pl-0 last:pr-0', className)} {...props} />
}
