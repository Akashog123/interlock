import { useEffect, useRef, useState } from 'react'
import { saveReview } from './api'
import { Empty, ErrorBlock, Modal, PageImage } from './components'
import { fileName, reviewItems, updatedWords } from './derive'
import type { OpenItem } from './derive'
import { href } from './router'
import type { Cite, Review, RunData } from './types'

function Item({ run, item, reviewed }: { run: RunData; item: OpenItem; reviewed: (review: Review) => void }) {
  const [resolving, setResolving] = useState(false)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [page, setPage] = useState<Cite | null>(null)
  const pending = useRef(false)
  const resolved = item.review?.decision === 'resolve'
  const submit = async (decision: 'resolve' | 'reopen') => {
    if (pending.current || (decision === 'resolve' && !note.trim())) return
    pending.current = true; setBusy(true); setError('')
    const result = await saveReview(run.id, { key: item.key, decision, note: decision === 'resolve' ? note.trim() : '', reviewer: 'Local reviewer' })
    pending.current = false; setBusy(false)
    if (result.error) setError(result.error)
    else if (result.data) { reviewed(result.data); setResolving(false); setNote('') }
  }
  return <article className="panel stack inbox-item"><div className="inline spread"><h2>{item.title}</h2><span className="muted small">{item.tool}</span></div><p className="muted small">{item.where}</p>
    {item.cite ? <div className="stack"><div className="inline spread"><p className="small"><span className="mono">{fileName(item.cite.doc)}</span> · page {item.cite.page}</p><button className="text-button small" onClick={() => setPage(item.cite!)}>Show page</button></div>{item.cite.verified ? <blockquote>“{item.cite.quote}”</blockquote> : <p className="muted small">Needs a person: this evidence quote has not been verified.</p>}</div> : <p className="muted small">No page evidence was attached to this hand-off.</p>}
    <div className="stack"><h3>Reason</h3><p>{item.reason}</p></div><div className="stack"><h3>What to check</h3><ul className="assumptions">{item.needs.map((text, index) => <li key={index}>{text}</li>)}</ul></div>
    {resolved && item.review && <div className="review-log stack"><h3>Resolved</h3><p className="muted small">{item.review.reviewer || 'Local reviewer'} · <time dateTime={item.review.time}>{updatedWords(item.review.time)}</time></p><p>{item.review.note || 'No note was recorded.'}</p></div>}
    {error && !resolving && <ErrorBlock error={error} retry={() => { void submit('reopen') }} />}
    <div className="inline"><button className={`btn ${resolved ? '' : 'primary'}`} disabled={busy} onClick={() => { if (resolved) void submit('reopen'); else { setError(''); setResolving(true) } }}>{busy ? 'Saving…' : resolved ? 'Reopen' : 'Resolve…'}</button>{item.requirement && <a className="btn" href={href(run.id, 'compliance', { step: item.step ?? '', pkg: item.pkg ?? '', req: item.requirement })}>Open in Compliance</a>}{item.key.startsWith('interface:') && <a className="btn" href={href(run.id, 'interfaces', { interface: item.key.slice(10) })}>Open in Interfaces</a>}</div>
    {resolving && <Modal title="Resolve item" close={() => { if (!busy) setResolving(false) }}><form className="stack" onSubmit={event => { event.preventDefault(); void submit('resolve') }}><label htmlFor="resolve-note">Resolution note (required)</label><textarea id="resolve-note" required maxLength={1900} value={note} onChange={event => setNote(event.target.value)} />{error && <p role="alert" className="muted">{error}</p>}<button className="btn primary" disabled={busy || !note.trim()} type="submit">{busy ? 'Saving…' : 'Resolve item'}</button></form></Modal>}
    {page && <Modal title="Document page" close={() => setPage(null)} drawer><PageImage cite={page} title="Review evidence" /></Modal>}
  </article>
}
export default function Needs({ run, query, reviewed }: { run: RunData; query: URLSearchParams; reviewed: (review: Review) => void }) {
  const [search, setSearch] = useState('')
  const items = reviewItems(run)
  const open = items.filter(item => item.review?.decision !== 'resolve')
  const resolved = items.filter(item => item.review?.decision === 'resolve')
  const tab = query.get('tab') === 'resolved' ? 'resolved' : 'open'
  const rows = (tab === 'open' ? open : resolved).filter(item => `${item.title} ${item.text} ${item.where} ${item.tool}`.toLocaleLowerCase().includes(search.toLocaleLowerCase()))
  const selected = rows.find(item => item.key === query.get('item')) ?? rows[0]
  const workspace = useRef<HTMLDivElement>(null)
  const requested = query.get('item')
  const previous = useRef(requested)
  useEffect(() => {
    if (matchMedia('(max-width:640px)').matches && requested !== previous.current) {
      if (requested) workspace.current?.querySelector<HTMLElement>('.back-link')?.focus()
      else workspace.current?.querySelector<HTMLElement>('.queue-row[aria-current=true]')?.focus()
    }
    previous.current = requested
  }, [requested])
  return <div ref={workspace} className={`inbox-workspace ${query.has('item') && selected ? 'has-selection' : ''}`}><section className="panel queue-panel"><div className="queue-toolbar stack"><nav className="tabs" aria-label="Review queue"><a aria-current={tab === 'open' ? 'page' : undefined} href={href(run.id, 'needs')}>Open ({open.length})</a><a aria-current={tab === 'resolved' ? 'page' : undefined} href={href(run.id, 'needs', { tab: 'resolved' })}>Resolved ({resolved.length})</a></nav><label><span className="sr-only">Search review items</span><input className="input queue-search" type="search" placeholder="Search review items" value={search} onChange={event => setSearch(event.target.value)} /></label></div>
    {!rows.length ? <Empty>{search ? 'No review items match this search.' : tab === 'open' ? 'No open decisions in this run.' : 'No resolved decisions yet.'}</Empty> : <div className="queue-rows">{rows.map(item => <a key={item.key} className="queue-row" aria-current={selected?.key === item.key ? 'true' : undefined} href={href(run.id, 'needs', { tab, item: item.key })}><span className="queue-first"><strong>{item.title}</strong><span className="muted small">{item.tool}</span></span><span className="queue-reason">{item.reason}</span></a>)}</div>}</section>
    <div className="inbox-detail stack"><a className="back-link text-button small" href={href(run.id, 'needs', { tab })}>← Back to queue</a>{selected ? <Item key={selected.key} run={run} item={selected} reviewed={reviewed} /> : <section className="panel"><Empty>Select a decision to inspect its evidence.</Empty></section>}</div>
  </div>
}
