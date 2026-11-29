import { useState, type ReactNode } from 'react'
import { Tooltip as Primitive } from 'radix-ui'
import { AnimatePresence, motion } from 'motion/react'
import { ease, quick } from '../../lib/motion.ts'

/** Hover help. The trigger must be focusable when the tip carries the only copy of the information.
 *  Controlled open + forceMount (Animate UI's pattern) so the close animation can play before unmount. */
export function Tooltip({ content, children, side }: { content: ReactNode; children: ReactNode; side?: 'top' | 'right' | 'bottom' | 'left' }) {
  const [open, setOpen] = useState(false)
  return <Primitive.Provider delayDuration={200}>
    <Primitive.Root open={open} onOpenChange={setOpen}>
      <Primitive.Trigger asChild>{children}</Primitive.Trigger>
      <AnimatePresence>
        {open && <Primitive.Portal forceMount>
          <Primitive.Content forceMount asChild side={side} sideOffset={6} collisionPadding={12}>
            <motion.div
              className="z-50 max-w-72 origin-(--radix-tooltip-content-transform-origin) rounded-lg border bg-popover px-3 py-2 text-xs text-popover-foreground shadow-pop"
              initial={{ opacity: 0, scale: 0.98 }}
              animate={{ opacity: 1, scale: 1, transition: { duration: quick, ease } }}
              exit={{ opacity: 0, scale: 0.98, transition: { duration: 0.09, ease } }}
            >
              {content}
            </motion.div>
          </Primitive.Content>
        </Primitive.Portal>}
      </AnimatePresence>
    </Primitive.Root>
  </Primitive.Provider>
}
