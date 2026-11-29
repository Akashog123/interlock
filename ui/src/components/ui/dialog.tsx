import type { ReactNode } from 'react'
import { Dialog as Primitive } from 'radix-ui'
import { X } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { cn } from '../../lib/utils.ts'
import { ease, fast, quick, travel } from '../../lib/motion.ts'
import { Button } from './button.tsx'

// Modal scales up from .96; side sheets slide from their edge. Close runs at ~60% of open, no bounce.
// Center uses Tailwind's `translate` property, which composes with motion's transform.
const sheet = (from: string) => ({
  initial: { x: from },
  animate: { x: 0, transition: { duration: fast, ease: travel } },
  exit: { x: from, transition: { duration: quick, ease: travel } },
})
const motions = {
  center: {
    initial: { opacity: 0, scale: 0.96 },
    animate: { opacity: 1, scale: 1, transition: { duration: fast, ease } },
    exit: { opacity: 0, scale: 0.96, transition: { duration: quick, ease } },
  },
  right: sheet('100%'),
  left: sheet('-100%'),
}

const positions = {
  center: 'top-1/2 left-1/2 max-h-[90svh] w-[calc(100%-32px)] max-w-md -translate-1/2 rounded-xl',
  right: 'inset-y-0 right-0 w-full max-w-[640px] border-y-0 border-r-0',
  left: 'inset-y-0 left-0 flex w-[min(288px,100%)] flex-col border-y-0 border-l-0 bg-background',
}

/** Controlled dialog; side sheets keep Radix focus management and dismissal. */
export function Dialog({ open, onOpenChange, title, description, side = 'center', trigger, className, children }: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description?: string
  side?: 'center' | 'right' | 'left'
  trigger?: ReactNode
  className?: string
  children: ReactNode
}) {
  return <Primitive.Root open={open} onOpenChange={onOpenChange}>
    {trigger && <Primitive.Trigger asChild>{trigger}</Primitive.Trigger>}
    <AnimatePresence>{open && <Primitive.Portal forceMount>
      <Primitive.Overlay forceMount asChild>
        <motion.div className="fixed inset-0 z-50 bg-black/45"
          initial={{ opacity: 0 }} animate={{ opacity: 1, transition: { duration: fast, ease } }} exit={{ opacity: 0, transition: { duration: quick, ease } }} />
      </Primitive.Overlay>
      <Primitive.Content forceMount asChild><motion.div {...motions[side]} className={cn(
        'fixed z-50 grid content-start gap-3 overflow-y-auto border border-border bg-card p-5 text-card-foreground shadow-pop',
        positions[side],
        className,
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
      </motion.div></Primitive.Content>
    </Primitive.Portal>}</AnimatePresence>
  </Primitive.Root>
}
