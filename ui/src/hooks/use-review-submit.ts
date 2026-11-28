// Owns named review submission, duplicate guards and transport errors.
import { useRef, useState } from 'react'
import { saveReview } from '../api/client.ts'
import type { Review } from '../domain/types.ts'
import { useReviewer, validName } from '../state/reviewer.ts'

export function useReviewSubmit(runId: string, onReviewed: (review: Review) => void) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pending = useRef(false)
  const reviewer = useReviewer()
  const named = validName(reviewer)
  const submitReview = async (review: Pick<Review, 'key' | 'decision' | 'note'>, onSaved: () => void) => {
    if (pending.current || !named) return
    pending.current = true
    setBusy(true)
    setError('')
    const result = await saveReview(runId, { ...review, reviewer })
    pending.current = false
    setBusy(false)
    if (result.error) setError(result.error)
    else if (result.data) { onReviewed(result.data); onSaved() }
  }
  return { busy, error, setError, named, submitReview }
}
