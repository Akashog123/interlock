import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { getPage } from './api'
import type { Result } from './api'
import { fileName, labels, number } from './derive'
import type { Cite, State, Verdict } from './types'

export function Pill({ value }: { value: Verdict | State | 'on_track' | 'at_risk' | 'past_order_by' }) {
  const tone = ['complies', 'PASS', 'on_track'].includes(value) ? 'pos' : ['deviates', 'INVESTIGATE', 'past_order_by'].includes(value) ? 'neg' : ['needs_human', 'INDETERMINATE', 'at_risk'].includes(value) ? 'warn' : ''
  const label = labels[value as Verdict] ?? ({ on_track: 'On track', at_risk: 'At risk', past_order_by: 'Past order-by' } as Record<string, string>)[value] ?? value
  return <span className={`pill ${tone}`}>{label}</span>
}
export function Empty({ children }: { children: ReactNode }) { return <div className="empty">{children}</div> }
export function Value({ value }: { value: number | null | undefined }) { return <span className={value == null ? 'missing' : undefined}>{number(value)}</span> }
export function ErrorBlock({ error, retry }: { error: string; retry: () => void }) {
  return <div className="error-block" role="status"><p>{error}</p><button className="btn" onClick={retry}>Retry</button></div>
}
export function Loading({ kind = 'rows' }: { kind?: 'rows' | 'map' | 'page' | 'control' }) {
  return <div aria-label="Loading" role="status">{kind === 'rows' ? Array.from({ length: 4 }, (_, i) => <div className="skeleton-row" key={i}><div className="skeleton" /></div>) : <div className={`skeleton loading-${kind}`} />}</div>
}
export function Modal({ title, close, children, drawer = false }: { title: string; close: () => void; children: ReactNode; drawer?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    ref.current?.showModal()
    return () => { previous?.focus() }
  }, [])
  return <dialog ref={ref} aria-label={title} className={drawer ? 'drawer stack' : 'dialog stack'} onCancel={event => { event.preventDefault(); close() }}>
    <div className="section-head"><h2>{title}</h2><button className="btn" onClick={close} aria-label={`Close ${title}`}>Close</button></div>
    {children}
  </dialog>
}
export function PageImage({ cite, title }: { cite: Cite; title: string }) {
  const [version, setVersion] = useState(0)
  const [state, setState] = useState<{ key: string; result: Result<{ url: string; highlight: boolean }> } | null>(null)
  const { doc, page, quote, verified } = cite
  const key = `${doc}:${page}:${quote}`
  useEffect(() => {
    if (!verified) return
    let active = true
    let url: string | undefined
    getPage(doc, page, quote).then(result => {
      url = result.data?.url
      if (active) setState({ key: `${doc}:${page}:${quote}`, result })
      else if (url) URL.revokeObjectURL(url)
    })
    return () => { active = false; if (url) URL.revokeObjectURL(url) }
  }, [doc, page, quote, verified, version])
  const result = state?.key === key ? state.result : null
  return <section className="page-view" aria-label={title}>
    <div className="page-header"><h3>{title}</h3><span className="muted small">Page {page}</span></div>
    <p className="mono small">{fileName(doc)}</p>
    {!verified ? <Empty>Needs a person: this quote has not been verified.</Empty> : <>
      <div className="page-sheet">{!result ? <Loading kind="page" /> : !result.data ? <ErrorBlock error={result.error} retry={() => setVersion(v => v + 1)} /> : <img src={result.data.url} alt={`${fileName(doc)}, page ${page}, with the cited passage highlighted`} onError={() => setState({ key, result: { data: null, error: 'This page image could not be displayed. Please retry.' } })} />}</div>
      {result?.data && !result.data.highlight && <p className="muted small">quote not found on this rendering; text verified by Interlock</p>}
      <blockquote className="page-quote">“{quote}”</blockquote>
    </>}
  </section>
}
