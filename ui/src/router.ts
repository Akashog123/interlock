import { useEffect, useState } from 'react'

export const screens = ['overview', 'interfaces', 'compliance', 'changes', 'bids', 'schedule', 'needs', 'runs'] as const
export type Screen = typeof screens[number]
export const screenNames: Record<Screen, string> = { overview: 'Overview', interfaces: 'Interfaces', compliance: 'Compliance', changes: 'Changes', bids: 'Bids', schedule: 'Schedule', needs: 'Needs a person', runs: 'Runs' }
export interface Route { run: string; screen: Screen; query: URLSearchParams }
export function parseRoute(hash: string): Route | null {
  const match = /^#\/runs\/([^/?]+)\/([^/?]+)(?:\?(.*))?$/.exec(hash)
  if (!match || !screens.includes(match[2] as Screen)) return null
  try { return { run: decodeURIComponent(match[1]), screen: match[2] as Screen, query: new URLSearchParams(match[3]) } }
  catch { return null }
}
export function href(run: string, screen: Screen, query: Record<string, string> = {}): string {
  const search = new URLSearchParams(query).toString()
  return `#/runs/${encodeURIComponent(run)}/${screen}${search ? `?${search}` : ''}`
}
export const newProjectHref = '#/new'
export function useHash() {
  const [hash, setHash] = useState(window.location.hash)
  useEffect(() => {
    const changed = () => setHash(window.location.hash)
    window.addEventListener('hashchange', changed)
    return () => window.removeEventListener('hashchange', changed)
  }, [])
  return hash
}
export function useRoute() {
  return parseRoute(useHash())
}
