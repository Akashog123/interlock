// Owns persisted theme choice and system theme changes.
import { useEffect, useRef, useState } from 'react'

export function useTheme() {
  const [theme, setTheme] = useState(() => {
    try {
      const value = localStorage.getItem('interlock-theme')
      if (value === 'light' || value === 'dark') return value
    } catch { /* Storage can be disabled in a private session. */ }
    return matchMedia('(prefers-color-scheme:dark)').matches ? 'dark' : 'light'
  })
  const manual = useRef(false)
  useEffect(() => {
    try { manual.current = ['light', 'dark'].includes(localStorage.getItem('interlock-theme') ?? '') }
    catch { /* Follow the OS when storage is unavailable. */ }
    const query = matchMedia('(prefers-color-scheme:dark)')
    const change = () => { if (!manual.current) setTheme(query.matches ? 'dark' : 'light') }
    query.addEventListener('change', change)
    return () => query.removeEventListener('change', change)
  }, [])
  useEffect(() => { document.documentElement.dataset.theme = theme }, [theme])
  const toggle = () => {
    const next = theme === 'light' ? 'dark' : 'light'
    manual.current = true
    setTheme(next)
    try { localStorage.setItem('interlock-theme', next) }
    catch { /* Theme remains usable for this session. */ }
  }
  return { theme, toggle }
}

