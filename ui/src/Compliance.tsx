import { useEffect, useRef, useState } from 'react'
import { saveReview } from './api'
import { Empty, ErrorBlock, Modal, PageImage, Pill } from './components'
import { label, complianceRows, fileName, findingKey, labels, latestReview, verdicts } from './derive'
import { href } from './router'
import type { ExtractResult, Finding, Requirement, Review, RunData, Verdict } from './types'

function FindingDetail({ run, step, finding, requirement, reviewed }: { run: RunData; step: string; finding: Finding; requirement?: Requirement; reviewed: (review: Review) => void }) {
  const [override, setOverride] = useState(false)
  const [verdict, setVerdict] = useState<Verdict>('needs_human')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pending = useRef(false)
  const key = findingKey(step, finding.requirement_id)
  const history = run.reviews.filter(review => review.key === key)
  const submit = async (decision: 'accept' | 'override') => {
    if (pending.current) return
    if (decision === 'override' && !reason.trim()) return
    pending.current = true
    setBusy(true); setError('')
    const result = await saveReview(run.id, { key, decision, note: decision === 'override' ? `${verdict}: ${reason.trim()}` : '', reviewer: 'Local reviewer' })
    setBusy(false); pending.current = false
    if (result.error) setError(result.error)
    else if (result.data) { reviewed(result.data); setOverride(false); setReason('') }
  }
  return <div className="stack document-pair">
    <section className="panel">{requirement ? <PageImage cite={requirement} title="Specification" /> : <Empty>Needs a person: the source requirement is missing from this run.</Empty>}</section>
    <section className="panel">{finding.verdict === 'missing' ? <div className="stack"><h3>Supplier document</h3><Empty>Not found in {fileName(finding.doc)}; confirm it is not in another volume</Empty></div> : finding.evidence ? <PageImage cite={finding.evidence} title="Supplier document" /> : <Empty>Needs a person: no verified supplier evidence was supplied.</Empty>}</section>
    <section className="panel finding-card stack"><div className="inline spread"><div className="inline"><Pill value={finding.verdict} /><span className="confidence">Confidence {finding.confidence}</span></div><span className="mono small">{finding.requirement_id}</span></div>
      <p>{finding.reason}</p><p className="muted small">Decided by {finding.decided_by === 'none' ? 'a person is needed' : finding.decided_by}</p>
      {finding.needs.length > 0 && <div className="stack"><h3>What to check</h3><ul className="assumptions">{finding.needs.map(text => <li key={text}>{text}</li>)}</ul></div>}
      {error && !override && <ErrorBlock error={error} retry={() => { void submit('accept') }} />}
      <div className="inline"><button className="btn" disabled={busy} onClick={() => { void submit('accept') }}>{busy && !override ? 'Saving…' : 'Accept'}</button><button className="btn" disabled={busy} onClick={() => { setError(''); setOverride(true) }}>Override…</button></div>
      {history.length > 0 && <div className="review-log"><h3>Reviews</h3><ul className="needs-list">{history.map((review, index) => <li key={`${review.time}:${index}`}><p>{review.reviewer || 'Local reviewer'} · <time dateTime={review.time}>{new Date(review.time).toLocaleString()}</time> · {review.decision}</p>{review.note && <p>{review.note}</p>}</li>)}</ul></div>}
    </section>
    {override && <Modal title="Override finding" close={() => { if (!busy) setOverride(false) }}><form className="stack" onSubmit={event => { event.preventDefault(); void submit('override') }}><div className="field"><label htmlFor="new-verdict">New verdict</label><select id="new-verdict" className="input" value={verdict} onChange={event => setVerdict(event.target.value as Verdict)}>{verdicts.map(value => <option value={value} key={value}>{labels[value]}</option>)}</select></div><div className="field"><label htmlFor="override-reason">Reason <span className="muted">(required)</span></label><textarea id="override-reason" required maxLength={1900} value={reason} onChange={event => setReason(event.target.value)} /></div>{error && <p role="alert" className="muted">{error}</p>}<button className="btn" type="submit" disabled={busy || !reason.trim()}>{busy ? 'Saving…' : 'Save override'}</button></form></Modal>}
  </div>
}

export default function Compliance({ run, query, retry, reviewed }: { run: RunData; query: URLSearchParams; retry: () => void; reviewed: (review: Review) => void }) {
  const rows = complianceRows(run)
  const current = rows.find(row => row.step === query.get('step')) ?? rows.find(row => row.name === query.get('pkg')) ?? rows[0]
  const filter = verdicts.find(value => value === query.get('verdict'))
  const findings = current?.data.findings.filter(finding => !filter || finding.verdict === filter) ?? []
  const lastSelection = useRef({ step: current?.step, requirement: query.get('req') })
  const listScroll = useRef(0)
  const selected = findings.find(finding => finding.requirement_id === query.get('req')) ?? findings.find(finding => lastSelection.current.step === current?.step && finding.requirement_id === lastSelection.current.requirement) ?? findings[0]
  const extract = run.steps.extract as ExtractResult | undefined
  const requirements = new Map((extract?.requirements ?? []).map(row => [row.id, row]))
  const queryFor = (extra: Record<string, string> = {}) => ({ step: current?.step ?? '', pkg: current?.name ?? '', ...(filter ? { verdict: filter } : {}), ...extra })
  const select = (id: string) => { listScroll.current = window.scrollY; lastSelection.current = { step: current?.step, requirement: id }; window.location.hash = href(run.id, 'compliance', queryFor({ req: id })) }
  const workspace = useRef<HTMLDivElement>(null)
  const previousSelection = useRef(query.get('req'))
  const requested = query.get('req')
  useEffect(() => {
    if (matchMedia('(max-width:780px)').matches && previousSelection.current !== requested) {
      if (requested) workspace.current?.querySelector<HTMLElement>('.back-link')?.focus()
      else { workspace.current?.querySelector<HTMLElement>('.finding-row[aria-selected=true]')?.focus({ preventScroll: true }); window.scrollTo({ top: listScroll.current }) }
    }
    previousSelection.current = requested
  }, [requested])
  return <div className="stack">
    {!rows.length ? <section className="panel"><Empty>No submittal steps in this run.</Empty></section> : <>
      <nav className="tabs" aria-label="Supplier documents">{rows.map(row => <a key={row.step} aria-current={current?.step === row.step ? 'page' : undefined} aria-selected={current?.step === row.step} href={href(run.id, 'compliance', { step: row.step, pkg: row.name })}>{row.name} · <span className="mono">{fileName(row.doc)}</span></a>)}</nav>
      <div className="count-filters" aria-label="Filter findings by verdict">{verdicts.map(value => <button className="count-filter" aria-pressed={filter === value} key={value} onClick={() => { window.location.hash = href(run.id, 'compliance', { step: current.step, pkg: current.name, ...(filter === value ? {} : { verdict: value }) }) }}><span>{labels[value]}</span><strong>{current.counts[value]}</strong></button>)}</div>
      {current.data.error ? <section className="panel"><ErrorBlock error={current.data.error} retry={retry} /></section> : <div ref={workspace} className={`compliance-workspace ${query.has('req') ? 'has-selection' : ''}`}>
        <section className="panel requirement-list" aria-label="Requirements"><div className="list-head inline spread"><h2>Requirements</h2><span className="muted small">{findings.length} {filter ? labels[filter].toLowerCase() : 'findings'}</span>{filter && <a className="text-button toggle-filter" href={href(run.id, 'compliance', { step: current.step, pkg: current.name })}>Show all</a>}</div>
          {!findings.length ? <Empty>No findings match this filter.</Empty> : <div className="finding-rows" role="listbox" aria-label="Requirement findings">{findings.map((finding, index) => {
            const requirement = requirements.get(finding.requirement_id)
            const review = latestReview(run.reviews, findingKey(current.step, finding.requirement_id))
            return <button className="finding-row" role="option" aria-selected={selected?.requirement_id === finding.requirement_id} key={finding.requirement_id} onClick={() => select(finding.requirement_id)} onKeyDown={event => {
              if (event.key === 'ArrowUp' || event.key === 'ArrowDown') { event.preventDefault(); const next = findings[Math.max(0, Math.min(findings.length - 1, index + (event.key === 'ArrowDown' ? 1 : -1)))]; select(next.requirement_id); const parent = event.currentTarget.parentElement; (parent?.children[findings.indexOf(next)] as HTMLElement)?.focus() }
            }}><span><span className="finding-title"><span className="mono muted small">{finding.requirement_id}</span><span className="parameter">{requirement ? label(requirement.parameter) : 'Requirement unavailable'}</span></span><span className="finding-quote">{requirement?.verified ? requirement.quote : 'Needs a person: quote not verified'}</span></span><span className="finding-status"><Pill value={finding.verdict} />{(review?.decision === 'accept' || review?.decision === 'override') && <span className="finding-review">{review.decision === 'override' ? 'Overridden' : 'Reviewed'}</span>}</span></button>
          })}</div>}
        </section>
        <div className="finding-detail stack"><a className="back-link text-button small" href={href(run.id, 'compliance', queryFor())}>← Back to requirements</a>{extract?.error && <section className="panel"><ErrorBlock error={extract.error} retry={retry} /></section>}{selected ? <FindingDetail key={findingKey(current.step, selected.requirement_id)} run={run} step={current.step} finding={selected} requirement={requirements.get(selected.requirement_id)} reviewed={reviewed} /> : <section className="panel"><Empty>Select a requirement to view its evidence.</Empty></section>}</div>
      </div>}
    </>}
  </div>
}
