// Owns clipboard writes, optional selection fallback and transient feedback.
import { useCallback, useEffect, useRef, useState } from 'react'

export function useCopy(text: string, fallback = 'Select the text and copy it', resetAfter?: number) {
  const [result, setResult] = useState({ text: '', message: '' })
  const block = useRef<HTMLPreElement>(null)
  const copy = useCallback(async () => {
    try { await navigator.clipboard.writeText(text); setResult({ text, message: 'Copied' }) }
    catch {
      const selection = block.current ? window.getSelection() : null
      if (block.current && selection) { selection.selectAllChildren(block.current); setResult({ text, message: 'Selected: press Ctrl+C' }) }
      else setResult({ text, message: fallback })
    }
  }, [text, fallback])
  useEffect(() => {
    if (!resetAfter || result.message !== 'Copied') return
    const timer = setTimeout(() => setResult({ text: '', message: '' }), resetAfter)
    return () => clearTimeout(timer)
  }, [result, resetAfter])
  return { block, copy, message: result.text === text ? result.message : '' }
}
