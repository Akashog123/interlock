/** Who is recording decisions on this machine. Kept in localStorage as a convenience; the server stores
 *  the name with every decision, which is the record that counts. */
import { useSyncExternalStore } from 'react'
import type { Review } from '../domain/types.ts'

const KEY = 'interlock-reviewer'
const listeners = new Set<() => void>()
let current: string | null = null

function read(): string {
  if (current === null) {
    try { current = (globalThis.localStorage?.getItem(KEY) ?? '').trim() }
    catch { current = '' } // storage can be disabled (private window); the name then lasts for this page only
  }
  return current
}

/** A usable name: what the server accepts (1-80 characters, not the old placeholder). */
export function validName(name: string): boolean {
  const trimmed = name.trim()
  return trimmed.length > 0 && trimmed.length <= 80 && trimmed.toLowerCase() !== 'local reviewer'
}

export function setReviewer(name: string): void {
  current = name.trim().slice(0, 80)
  try { globalThis.localStorage?.setItem(KEY, current) } catch { /* kept in memory for this page */ }
  listeners.forEach(listener => listener())
}

export function useReviewer(): string {
  return useSyncExternalStore(listener => { listeners.add(listener); return () => { listeners.delete(listener) } }, read, read)
}

/** How an earlier decision's author is shown: records from before names were required have none. */
export function reviewerLabel(review: Pick<Review, 'reviewer'>): string {
  return validName(review.reviewer ?? '') ? review.reviewer.trim() : 'unnamed (recorded before names were required)'
}
