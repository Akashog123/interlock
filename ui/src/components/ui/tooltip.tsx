import type { ReactNode } from 'react'
import { Tooltip as Primitive } from 'radix-ui'

/** Hover help. The trigger must be focusable when the tip carries the only copy of the information. */
export function Tooltip({ content, children }: { content: ReactNode; children: ReactNode }) {
  return <Primitive.Provider delayDuration={200}>
    <Primitive.Root>
      <Primitive.Trigger asChild>{children}</Primitive.Trigger>
      <Primitive.Portal>
        <Primitive.Content sideOffset={6} collisionPadding={12} className="z-50 max-w-72 rounded-lg border bg-popover px-3 py-2 text-xs text-popover-foreground shadow-pop">
          {content}
        </Primitive.Content>
      </Primitive.Portal>
    </Primitive.Root>
  </Primitive.Provider>
}
