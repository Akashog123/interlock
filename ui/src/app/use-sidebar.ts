// Owns the desktop sidebar's collapsed state: remembered per device, toggled with Ctrl/Cmd+B.
import { useCallback, useEffect, useState } from 'react'

const KEY = 'interlock-sidebar'

export function useSidebar() {
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem(KEY) === 'collapsed' }
    catch { return false /* Storage can be disabled in a private session. */ }
  })
  const toggle = useCallback(() => setCollapsed(value => !value), [])
  useEffect(() => {
    try { localStorage.setItem(KEY, collapsed ? 'collapsed' : 'expanded') }
    catch { /* The choice holds for this session. */ }
  }, [collapsed])
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== 'b' || !(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey) return
      // Leave Ctrl+B to text fields (bold in editors, browser defaults elsewhere).
      if (event.target instanceof Element && event.target.closest('input, textarea, select, [contenteditable="true"]')) return
      event.preventDefault()
      toggle()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [toggle])
  return { collapsed, toggle }
}
