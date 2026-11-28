import type { ReactNode } from 'react'
import { Dialog as Primitive } from 'radix-ui'
import { X } from 'lucide-react'
import { cn } from '../../lib/utils.ts'
import { Button } from './button.tsx'

const positions = {
  center: 'top-1/2 left-1/2 max-h-[90svh] w-[calc(100%-32px)] max-w-md -translate-1/2 rounded-xl',
  right: 'inset-y-0 right-0 w-full max-w-[640px] border-y-0 border-r-0',
  left: 'inset-y-0 left-0 flex w-[min(288px,100%)] flex-col border-y-0 border-l-0 bg-background',
}

/** Controlled dialog; side sheets keep Radix focus management and dismissal. */
export function Dialog({ open, onOpenChange, title, description, side = 'center', trigger, children }: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description?: string
  side?: 'center' | 'right' | 'left'
  trigger?: ReactNode
  children: ReactNode
}) {
  return <Primitive.Root open={open} onOpenChange={onOpenChange}>
    {trigger && <Primitive.Trigger asChild>{trigger}</Primitive.Trigger>}
    <Primitive.Portal>
      <Primitive.Overlay className="fixed inset-0 z-50 bg-black/45" />
      <Primitive.Content className={cn(
        'fixed z-50 grid content-start gap-3 overflow-y-auto border border-border bg-card p-5 text-card-foreground shadow-pop',
        'data-[state=open]:animate-[dialog-in_150ms_cubic-bezier(0.22,1,0.36,1)]',
        positions[side],
      )}>
        <div className="sticky -top-5 z-10 -mx-5 -mt-5 flex items-center justify-between gap-3 bg-inherit px-5 pt-5 pb-2">
          <Primitive.Title asChild><h2 className="min-w-0 [overflow-wrap:anywhere]">{title}</h2></Primitive.Title>
          <Primitive.Close asChild>
            <Button variant="ghost" size="icon" aria-label={`Close ${title}`}><X /></Button>
          </Primitive.Close>
        </div>
        <Primitive.Description className={cn('text-sm text-muted-foreground', !description && 'sr-only')}>
          {description || title}
        </Primitive.Description>
        {children}
      </Primitive.Content>
    </Primitive.Portal>
  </Primitive.Root>
}
