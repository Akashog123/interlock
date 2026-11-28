// Owns focus and scroll restoration when a list opens or closes its detail.
import { useEffect, useRef } from 'react'

export function useListDetailFocus(requested: string | null, selector: string) {
  const workspace = useRef<HTMLDivElement>(null)
  const previous = useRef(requested)
  const listScroll = useRef(0)
  useEffect(() => {
    if (previous.current === requested) return
    const back = workspace.current?.querySelector<HTMLElement>('[data-back]')
    if (requested && back?.getClientRects().length) back.focus()
    if (!requested) {
      workspace.current?.querySelector<HTMLElement>(selector)?.focus({ preventScroll: true })
      window.scrollTo({ top: listScroll.current })
    }
    previous.current = requested
  }, [requested, selector])
  const rememberScroll = () => { listScroll.current = window.scrollY }
  return { workspace, rememberScroll }
}
